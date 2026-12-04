"""Reading ERC-20 metadata. Tokens are untrusted: names can be junk or an attempt to mislead."""

import logging

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Token
from app.rpc import Reverted, Rpc, RpcError

log = logging.getLogger(__name__)

SYMBOL = "0x95d89b41"
DECIMALS = "0x313ce567"
MAX_SYMBOL = 12


def decode_string(data: str) -> str | None:
    """A string return value, or the bytes32 some old tokens (MKR) return instead."""
    raw = bytes.fromhex(data[2:]) if data.startswith("0x") else b""
    try:
        if len(raw) >= 64:
            offset = int.from_bytes(raw[:32], "big")
            length = int.from_bytes(raw[offset : offset + 32], "big")
            value = raw[offset + 32 : offset + 32 + length]
        elif len(raw) == 32:
            value = raw.rstrip(b"\x00")
        else:
            return None
        text = value.decode("utf-8")
    except (UnicodeDecodeError, ValueError):
        return None
    text = "".join(ch for ch in text if ch.isalnum() or ch in "._-$")[:MAX_SYMBOL]
    return text or None


def decode_decimals(data: str) -> int | None:
    try:
        value = int(data, 16)
    except ValueError:
        return None
    return value if 0 <= value <= 36 else None


async def fetch_metadata(rpc: Rpc, address: str) -> tuple[str | None, int | None]:
    symbol = decimals = None
    try:
        symbol = decode_string(await rpc.eth_call(address, SYMBOL))
        decimals = decode_decimals(await rpc.eth_call(address, DECIMALS))
    except Reverted:
        pass  # not an ERC-20, or a token without these functions
    except RpcError as error:
        log.warning("token metadata for %s failed: %s", address, error)
    return symbol, decimals


async def known_tokens(
    session: AsyncSession, chain_id: int, addresses: set[str]
) -> dict[str, Token]:
    if not addresses:
        return {}
    rows = await session.scalars(
        select(Token).where(Token.chain_id == chain_id, Token.address.in_(addresses))
    )
    return {token.address: token for token in rows}


async def save_tokens(
    session: AsyncSession, chain_id: int, metadata: dict[str, tuple[str | None, int | None]]
) -> None:
    for address, (symbol, decimals) in metadata.items():
        statement = insert(Token).values(
            chain_id=chain_id, address=address, symbol=symbol, decimals=decimals
        )
        await session.execute(statement.on_conflict_do_nothing())
