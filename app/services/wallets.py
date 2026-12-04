"""A wallet is one address of one user, watched on one or more chains."""

from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.chains import CHAINS
from app.db.models import Event, Watch

MAX_WALLETS = 10
DEFAULT_CHAINS = ("ethereum", "base", "polygon", "bsc", "arbitrum")  # the testnet is opt-in


class WalletLimit(Exception):
    pass


@dataclass
class Wallet:
    address: str
    label: str | None
    paused: bool
    chain_ids: set[int] = field(default_factory=set)
    min_usd: Decimal = Decimal(0)
    hide_unknown: bool = True


def _group(rows) -> list[Wallet]:
    wallets: dict[str, Wallet] = {}
    for watch in rows:
        wallet = wallets.setdefault(
            watch.address,
            Wallet(
                watch.address,
                watch.label,
                watch.paused,
                min_usd=watch.min_usd,
                hide_unknown=watch.hide_unknown,
            ),
        )
        wallet.chain_ids.add(watch.chain_id)
    return list(wallets.values())


async def list_wallets(session: AsyncSession, user_id: int) -> list[Wallet]:
    rows = await session.scalars(select(Watch).where(Watch.user_id == user_id).order_by(Watch.id))
    return _group(rows)


async def get_wallet(session: AsyncSession, user_id: int, address: str) -> Wallet | None:
    rows = await session.scalars(
        select(Watch).where(Watch.user_id == user_id, Watch.address == address)
    )
    wallets = _group(rows)
    return wallets[0] if wallets else None


async def add_wallet(
    session: AsyncSession, user_id: int, address: str, label: str | None
) -> Wallet:
    """Starts watching on the default chains, or just renames a wallet already watched."""
    existing = await get_wallet(session, user_id, address)
    if existing:
        if label:
            await session.execute(
                update(Watch)
                .where(Watch.user_id == user_id, Watch.address == address)
                .values(label=label)
            )
            existing.label = label
        return existing
    if len(await list_wallets(session, user_id)) >= MAX_WALLETS:
        raise WalletLimit
    for key in DEFAULT_CHAINS:
        session.add(
            Watch(user_id=user_id, chain_id=CHAINS[key].chain_id, address=address, label=label)
        )
    await session.flush()
    return (await get_wallet(session, user_id, address)) or Wallet(address, label, False)


async def toggle_chain(
    session: AsyncSession, user_id: int, address: str, chain_id: int
) -> bool | None:
    """Turns a chain on or off. Returns the new state, or None if it was the last chain."""
    wallet = await get_wallet(session, user_id, address)
    if wallet is None:
        return None
    if chain_id in wallet.chain_ids:
        if len(wallet.chain_ids) == 1:
            return None
        await session.execute(
            delete(Watch).where(
                Watch.user_id == user_id, Watch.address == address, Watch.chain_id == chain_id
            )
        )
        return False
    session.add(
        Watch(
            user_id=user_id,
            chain_id=chain_id,
            address=address,
            label=wallet.label,
            paused=wallet.paused,
            min_usd=wallet.min_usd,
            hide_unknown=wallet.hide_unknown,
        )
    )
    return True


MINIMUMS = (Decimal(0), Decimal(1), Decimal(10), Decimal(100), Decimal(1000))


async def cycle_minimum(session: AsyncSession, user_id: int, address: str) -> Decimal | None:
    """Moves to the next preset minimum in dollars (off, 1, 10, 100, 1000, off, ...)."""
    wallet = await get_wallet(session, user_id, address)
    if wallet is None:
        return None
    index = MINIMUMS.index(wallet.min_usd) if wallet.min_usd in MINIMUMS else -1
    new = MINIMUMS[(index + 1) % len(MINIMUMS)]
    await session.execute(
        update(Watch).where(Watch.user_id == user_id, Watch.address == address).values(min_usd=new)
    )
    return new


async def toggle_unknown(session: AsyncSession, user_id: int, address: str) -> bool | None:
    """Switches whether transfers of unrecognized tokens are hidden. Returns the new state."""
    wallet = await get_wallet(session, user_id, address)
    if wallet is None:
        return None
    new = not wallet.hide_unknown
    await session.execute(
        update(Watch)
        .where(Watch.user_id == user_id, Watch.address == address)
        .values(hide_unknown=new)
    )
    return new


async def set_paused(session: AsyncSession, user_id: int, address: str, paused: bool) -> None:
    mine = select(Watch.id).where(Watch.user_id == user_id, Watch.address == address)
    values = {"paused": paused}
    if paused:
        # Whatever was found but not yet delivered is dropped, so resuming does not replay it.
        await session.execute(
            update(Event)
            .where(Event.watch_id.in_(mine), Event.notified_at.is_(None))
            .values(notified_at=func.now())
        )
    else:
        values["start_block"] = 0  # report from the moment of resuming
    await session.execute(
        update(Watch).where(Watch.user_id == user_id, Watch.address == address).values(**values)
    )


async def remove_wallet(session: AsyncSession, user_id: int, address: str) -> None:
    await session.execute(delete(Watch).where(Watch.user_id == user_id, Watch.address == address))
