"""Current balances of a wallet: the native coin and the well-known tokens on each chain."""

import logging
from dataclasses import dataclass, field
from decimal import Decimal, localcontext
from html import escape

from app.chains import BY_ID, Chain
from app.known_tokens import KNOWN, KnownToken
from app.rpc import RpcError, RpcUnavailable, gather_limited
from app.services.addresses import checksummed, short
from app.services.format import format_amount
from app.services.prices import PriceFeed
from app.services.scanner import ChainRpc
from app.services.wallets import Wallet

log = logging.getLogger(__name__)

BALANCE_OF = "0x70a08231"
FAILED = (RpcError, RpcUnavailable, OSError, ValueError)


@dataclass
class ChainBalance:
    chain: Chain
    native: int | None = None
    tokens: list[tuple[KnownToken, int]] = field(default_factory=list)
    failed: bool = False


async def chain_balance(chain: Chain, rpc: ChainRpc, address: str) -> ChainBalance:
    result = ChainBalance(chain)
    known = KNOWN.get(chain.chain_id, {})
    owner = address[2:].rjust(64, "0")
    try:
        native, *amounts = await gather_limited(
            [rpc.get_balance(address)]
            + [rpc.eth_call(token, BALANCE_OF + owner) for token in known],
            limit=6,
        )
    except FAILED as error:
        log.warning("balance on %s failed: %s", chain.key, error)
        result.failed = True
        return result
    result.native = native
    for token, raw in zip(known.values(), amounts, strict=True):
        amount = int(raw, 16) if raw not in ("0x", "") else 0
        if amount:
            result.tokens.append((token, amount))
    return result


async def wallet_balances(rpcs: dict[str, ChainRpc], wallet: Wallet) -> list[ChainBalance]:
    chains = [BY_ID[chain_id] for chain_id in sorted(wallet.chain_ids) if chain_id in BY_ID]
    jobs = [
        chain_balance(chain, rpcs[chain.key], wallet.address)
        for chain in chains
        if chain.key in rpcs
    ]
    return list(await gather_limited(jobs, limit=5))


async def render(wallet: Wallet, balances: list[ChainBalance], prices: PriceFeed) -> str:
    title = escape(wallet.label) if wallet.label else short(checksummed(wallet.address))
    lines = [f"💰 <b>{title}</b>", f"<code>{checksummed(wallet.address)}</code>", ""]
    total = Decimal(0)
    priced_everything = True
    for item in balances:
        if item.failed:
            lines.append(f"<b>{escape(item.chain.name)}</b>: unavailable right now")
            priced_everything = False
            continue
        parts = []
        if item.native:
            parts.append(f"{format_amount(item.native, 18)} {item.chain.symbol}")
            price = await prices.usd(item.chain.price_id)
            if price is None:
                priced_everything = priced_everything and item.chain.price_id is None
            else:
                with localcontext() as context:
                    context.prec = 120
                    total += Decimal(item.native).scaleb(-18) * price
        for token, amount in item.tokens:
            parts.append(f"{format_amount(amount, token.decimals)} {escape(token.symbol)}")
            price = await prices.usd(token.price)
            if price is None:
                priced_everything = False
            else:
                with localcontext() as context:
                    context.prec = 120
                    total += Decimal(amount).scaleb(-token.decimals) * price
        shown = " · ".join(parts) if parts else "nothing found"
        lines.append(f"<b>{escape(item.chain.name)}</b>: {shown}")
    if any(not b.failed for b in balances):
        suffix = "" if priced_everything else " (some amounts could not be priced)"
        lines.append(f"\nTotal ≈ ${total:,.2f}{suffix}")
        lines.append("Counts native coins and well-known tokens only. Testnet coins have no value.")
    return "\n".join(lines)
