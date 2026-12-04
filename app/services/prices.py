"""Dollar prices of native coins from CoinGecko's free endpoint, cached for a few minutes.

If the price is unavailable the answer is None and callers show the transfer anyway:
the filter must never hide something because a price service was down.
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from decimal import Decimal

import aiohttp

from app.chains import CHAINS

log = logging.getLogger(__name__)

URL = "https://api.coingecko.com/api/v3/simple/price"
IDS = sorted({c.price_id for c in CHAINS.values() if c.price_id})
TTL = 300  # seconds a price is considered fresh
RETRY_AFTER_FAILURE = 60


async def fetch_from_coingecko() -> dict[str, Decimal]:
    timeout = aiohttp.ClientTimeout(total=10)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        params = {"ids": ",".join(IDS), "vs_currencies": "usd"}
        async with session.get(URL, params=params) as response:
            response.raise_for_status()
            body = await response.json()
    return {key: Decimal(str(value["usd"])) for key, value in body.items() if "usd" in value}


class PriceFeed:
    def __init__(self, fetch: Callable[[], Awaitable[dict[str, Decimal]]] = fetch_from_coingecko):
        self._fetch = fetch
        self._prices: dict[str, Decimal] = {}
        self._fresh_until = 0.0
        self._lock = asyncio.Lock()

    async def usd(self, price_id: str | None) -> Decimal | None:
        if price_id == "usd":
            return Decimal(1)
        if price_id is None:
            return None
        async with self._lock:
            if time.monotonic() >= self._fresh_until:
                try:
                    self._prices = await self._fetch()
                    self._fresh_until = time.monotonic() + TTL
                except Exception as error:  # noqa: BLE001 - any failure means "no fresh price"
                    log.warning("price lookup failed: %s", error)
                    self._fresh_until = time.monotonic() + RETRY_AFTER_FAILURE
        return self._prices.get(price_id)
