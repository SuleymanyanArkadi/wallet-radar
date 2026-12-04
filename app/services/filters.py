"""Decides whether a stored event is worth a message for a given wallet."""

from decimal import Decimal, localcontext

from app.chains import BY_ID
from app.db.models import Event, Watch
from app.known_tokens import known_token
from app.services.prices import PriceFeed

NATIVE_DECIMALS = 18


async def usd_value(event: Event, prices: PriceFeed) -> Decimal | None:
    """The dollar value of the transfer, or None if it cannot be priced."""
    if event.kind == "native":
        price_id, decimals = BY_ID[event.chain_id].price_id, NATIVE_DECIMALS
    else:
        known = known_token(event.chain_id, event.token_address)
        if known is None:
            return None
        price_id, decimals = known.price, known.decimals
    price = await prices.usd(price_id)
    if price is None:
        return None
    with localcontext() as context:
        context.prec = 120
        return Decimal(int(event.amount)).scaleb(-decimals) * price


async def wanted(event: Event, watch: Watch, prices: PriceFeed) -> bool:
    if event.kind == "approval":
        return True  # only the owner can grant one, so it is never spam, whatever the token
    if event.kind == "erc20" and known_token(event.chain_id, event.token_address) is None:
        return not watch.hide_unknown
    if watch.min_usd > 0:
        value = await usd_value(event, prices)
        if value is not None and value < watch.min_usd:
            return False
    return True
