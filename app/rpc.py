"""A small JSON-RPC client for EVM nodes with failover between endpoints."""

import asyncio
import json
import logging
import re

import aiohttp

log = logging.getLogger(__name__)

TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
APPROVAL_TOPIC = "0x8c5be1e5ebec7d5bd14f71427d1e84f3dd0314c0f7b2291e5b200ac8c7c3b925"

# Phrases providers use when a log query covers too much.
RANGE_HINTS = (
    "block range",
    "range too",
    "range is",
    "too wide",
    "more than",
    "specify an address",
    "too large",
    "response size",
    "results",
)


class RpcError(Exception):
    def __init__(self, code: int | None, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


class RangeLimit(RpcError):
    """The provider refuses this eth_getLogs range; ask for fewer blocks."""


class Reverted(RpcError):
    """An eth_call that reverts: the contract is not what we expected, retrying is pointless."""


class RpcUnavailable(Exception):
    """Every endpoint failed."""


def classify(error: dict) -> RpcError:
    code, message = error.get("code"), str(error.get("message", ""))
    lowered = message.lower()
    if "revert" in lowered or code == 3:
        return Reverted(code, message)
    if any(hint in lowered for hint in RANGE_HINTS):
        return RangeLimit(code, message)
    return RpcError(code, message)


_URL_SECRET = re.compile(r"(/v2/|/v3/|[?&](?:apikey|api_key|key)=)[A-Za-z0-9_\-]+", re.IGNORECASE)


def redact(text: str) -> str:
    """Hides API keys that providers put into URLs, so they never reach logs or messages."""
    return _URL_SECRET.sub(r"\1***", text)


def hex_to_int(value: str) -> int:
    return int(value, 16)


class Rpc:
    def __init__(self, urls: tuple[str, ...] | list[str], timeout: float = 15) -> None:
        if not urls:
            raise ValueError("at least one RPC URL is required")
        self.urls = list(urls)
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._session: aiohttp.ClientSession | None = None
        self._preferred = 0  # the endpoint that worked last

    async def close(self) -> None:
        if self._session:
            await self._session.close()

    async def call(self, method: str, params: list):
        last: Exception | None = None
        for step in range(len(self.urls)):
            index = (self._preferred + step) % len(self.urls)
            try:
                result = await self._post(self.urls[index], method, params)
            except (RangeLimit, Reverted):
                raise
            except (RpcError, aiohttp.ClientError, TimeoutError, ValueError) as error:
                # aiohttp errors carry the full URL, which may contain an API key.
                code = error.code if isinstance(error, RpcError) else getattr(error, "status", None)
                last = RpcError(code, redact(str(error)))
                log.warning("RPC %s failed on endpoint %d: %s", method, index, last)
                continue
            self._preferred = index
            return result
        raise RpcUnavailable(f"{method}: all {len(self.urls)} endpoints failed") from last

    async def _post(self, url: str, method: str, params: list):
        if self._session is None:
            self._session = aiohttp.ClientSession(timeout=self._timeout)
        payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        async with self._session.post(url, json=payload) as response:
            text = await response.text()
            body = None
            try:
                body = json.loads(text)
            except ValueError:
                pass
            if isinstance(body, dict) and body.get("error"):
                raise classify(body["error"])
            if response.status == 400 and method == "eth_getLogs":
                raise RangeLimit(400, "HTTP 400 on eth_getLogs")
            response.raise_for_status()
            if not isinstance(body, dict) or "result" not in body:
                raise ValueError("not a JSON-RPC response")
            return body["result"]

    # The calls the scanner needs.

    async def block_number(self) -> int:
        return hex_to_int(await self.call("eth_blockNumber", []))

    async def get_block(self, number: int) -> dict | None:
        return await self.call("eth_getBlockByNumber", [hex(number), True])

    async def get_logs(self, from_block: int, to_block: int, topics: list) -> list[dict]:
        query = {"fromBlock": hex(from_block), "toBlock": hex(to_block), "topics": topics}
        logs = await self.call("eth_getLogs", [query])
        return [log_ for log_ in logs if not log_.get("removed")]

    async def tx_succeeded(self, tx_hash: str) -> bool:
        receipt = await self.call("eth_getTransactionReceipt", [tx_hash])
        return bool(receipt) and receipt.get("status") == "0x1"

    async def get_balance(self, address: str) -> int:
        return hex_to_int(await self.call("eth_getBalance", [address, "latest"]))

    async def eth_call(self, to: str, data: str) -> str:
        return await self.call("eth_call", [{"to": to, "data": data}, "latest"])


async def gather_limited(coros, limit: int = 4):
    """Runs coroutines at most `limit` at a time and returns results in order."""
    semaphore = asyncio.Semaphore(limit)

    async def run(coro):
        async with semaphore:
            return await coro

    return await asyncio.gather(*(run(c) for c in coros))
