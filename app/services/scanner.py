"""Finds transfers of watched addresses on one chain and stores them as events.

Each pass reads the blocks between the saved cursor and the head minus a few confirmations.
Events and the new cursor are written in one transaction, so a crash loses nothing and a
rescan cannot create duplicates (the events table has a unique key).
"""

import asyncio
import logging
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.chains import Chain
from app.db.models import ChainCursor, Event, Watch
from app.rpc import APPROVAL_TOPIC, TRANSFER_TOPIC, RangeLimit, gather_limited, hex_to_int
from app.services.tokens import fetch_metadata, known_tokens, save_tokens

log = logging.getLogger(__name__)

# If the bot was off for longer than this many blocks, the gap is skipped (and logged).
MAX_CATCH_UP_BLOCKS = 600
ADDRESS_CHUNK = 50


class ChainRpc(Protocol):
    async def block_number(self) -> int: ...
    async def get_block(self, number: int) -> dict | None: ...
    async def get_logs(self, from_block: int, to_block: int, topics: list) -> list[dict]: ...
    async def tx_succeeded(self, tx_hash: str) -> bool: ...
    async def get_balance(self, address: str) -> int: ...
    async def eth_call(self, to: str, data: str) -> str: ...


@dataclass
class ScanState:
    """Lives as long as the process: the log range the provider has been willing to serve."""

    max_range: int


def topic_address(topic: str) -> str:
    return "0x" + topic[-40:].lower()


def address_topic(address: str) -> str:
    return "0x" + address[2:].rjust(64, "0")


def _direction(address: str, sender: str, recipient: str | None) -> tuple[str, str | None]:
    """The direction relative to a watched address, and the other side of the transfer."""
    if sender == address and recipient == address:
        return "self", address
    if sender == address:
        return "out", recipient
    return "in", sender


async def scan_once(
    sessions: async_sessionmaker[AsyncSession],
    chain: Chain,
    rpc: ChainRpc,
    state: ScanState,
) -> int:
    """Scans up to the safe head. Returns how many new events were stored."""
    async with sessions() as session:
        watches = (
            await session.scalars(
                select(Watch).where(Watch.chain_id == chain.chain_id, Watch.paused.is_(False))
            )
        ).all()
        cursor = await session.get(ChainCursor, chain.chain_id)
    if not watches:
        return 0

    head = await rpc.block_number()
    safe = head - chain.confirmations
    # A new watch (start_block 0) reports what happens from now on, never old history.
    fresh = [w for w in watches if w.start_block == 0]
    if fresh:
        async with sessions.begin() as session:
            await session.execute(
                update(Watch)
                .where(Watch.id.in_([w.id for w in fresh]))
                .values(start_block=safe + 1)
            )
        for watch in fresh:
            watch.start_block = safe + 1
    first = min(w.start_block for w in watches)
    last = max(cursor.last_block if cursor else first - 1, first - 1)
    if safe - last > MAX_CATCH_UP_BLOCKS:
        if cursor:
            log.warning(
                "%s: skipping %d blocks the bot was not running for", chain.key, safe - last
            )
        last = safe - MAX_CATCH_UP_BLOCKS
    stored = 0
    while last < safe:
        start = last + 1
        end = min(start + state.max_range - 1, safe)
        try:
            stored += await _scan_range(sessions, chain, rpc, watches, start, end)
        except RangeLimit as error:
            if end == start:
                raise
            state.max_range = max(1, (end - start + 1) // 2)
            log.info(
                "%s: provider refused the range (%s); now %d", chain.key, error, state.max_range
            )
            continue
        last = end
    return stored


async def _scan_range(
    sessions: async_sessionmaker[AsyncSession],
    chain: Chain,
    rpc: ChainRpc,
    watches: list[Watch],
    start: int,
    end: int,
) -> int:
    by_address: dict[str, list[Watch]] = {}
    for watch in watches:
        by_address.setdefault(watch.address, []).append(watch)

    found = await _token_transfers(rpc, by_address, start, end)
    found += await _approvals(rpc, by_address, start, end)
    if chain.scan_native:
        found += await _native_transfers(rpc, by_address, start, end)

    token_addresses = {item["token"] for item in found if item["token"]}
    async with sessions() as session:
        cached = await known_tokens(session, chain.chain_id, token_addresses)
    fresh = {}
    for address in token_addresses - cached.keys():
        fresh[address] = await fetch_metadata(rpc, address)

    rows = []
    for item in found:
        for watch in item["watches"]:
            if item["block"] < watch.start_block:
                continue
            if item["kind"] == "approval":
                direction, other = "out", item["to"]  # only the owner can grant an allowance
            else:
                direction, other = _direction(watch.address, item["from"], item["to"])
            rows.append(
                {
                    "watch_id": watch.id,
                    "chain_id": chain.chain_id,
                    "kind": item["kind"],
                    "direction": direction,
                    "token_address": item["token"],
                    "counterparty": other,
                    "amount": item["amount"],
                    "tx_hash": item["tx"],
                    "log_index": item["log_index"],
                    "block_number": item["block"],
                }
            )

    async with sessions.begin() as session:
        await save_tokens(session, chain.chain_id, fresh)
        stored = 0
        if rows:
            statement = (
                insert(Event).values(rows).on_conflict_do_nothing(constraint="events_unique")
            )
            stored = len((await session.execute(statement.returning(Event.id))).all())
        cursor = insert(ChainCursor).values(chain_id=chain.chain_id, last_block=end)
        await session.execute(
            cursor.on_conflict_do_update(
                index_elements=[ChainCursor.chain_id], set_={"last_block": end}
            )
        )
    return stored


async def _token_transfers(
    rpc: ChainRpc, by_address: dict[str, list[Watch]], start: int, end: int
) -> list[dict]:
    addresses = list(by_address)
    logs: dict[tuple[str, int], dict] = {}
    for offset in range(0, len(addresses), ADDRESS_CHUNK):
        chunk = [address_topic(a) for a in addresses[offset : offset + ADDRESS_CHUNK]]
        for topics in (
            [TRANSFER_TOPIC, None, chunk],  # to a watched address
            [TRANSFER_TOPIC, chunk],  # from a watched address
        ):
            for entry in await rpc.get_logs(start, end, topics):
                if len(entry["topics"]) == 3:  # four topics would be an NFT transfer
                    logs[(entry["transactionHash"], hex_to_int(entry["logIndex"]))] = entry

    found = []
    for (tx, log_index), entry in logs.items():
        sender, recipient = topic_address(entry["topics"][1]), topic_address(entry["topics"][2])
        amount = hex_to_int(entry["data"]) if entry["data"] not in ("0x", "") else 0
        if amount == 0:
            continue  # zero-value transfers are how address-poisoning scams start
        matched = {w.id: w for a in (sender, recipient) for w in by_address.get(a, [])}
        found.append(
            {
                "kind": "erc20",
                "token": entry["address"].lower(),
                "from": sender,
                "to": recipient,
                "amount": amount,
                "tx": tx,
                "log_index": log_index,
                "block": hex_to_int(entry["blockNumber"]),
                "watches": list(matched.values()),
            }
        )
    return found


async def _approvals(
    rpc: ChainRpc, by_address: dict[str, list[Watch]], start: int, end: int
) -> list[dict]:
    """Allowances granted by a watched address (ERC-20 Approval, the owner is topic 1)."""
    addresses = list(by_address)
    found = []
    for offset in range(0, len(addresses), ADDRESS_CHUNK):
        chunk = [address_topic(a) for a in addresses[offset : offset + ADDRESS_CHUNK]]
        for entry in await rpc.get_logs(start, end, [APPROVAL_TOPIC, chunk]):
            if len(entry["topics"]) != 3:  # four topics would be an NFT approval
                continue
            owner, spender = topic_address(entry["topics"][1]), topic_address(entry["topics"][2])
            found.append(
                {
                    "kind": "approval",
                    "token": entry["address"].lower(),
                    "from": owner,
                    "to": spender,
                    # An allowance of 0 is a revocation, so zero is kept here.
                    "amount": hex_to_int(entry["data"]) if entry["data"] not in ("0x", "") else 0,
                    "tx": entry["transactionHash"],
                    "log_index": hex_to_int(entry["logIndex"]),
                    "block": hex_to_int(entry["blockNumber"]),
                    "watches": list(by_address.get(owner, [])),
                }
            )
    return found


async def _native_transfers(
    rpc: ChainRpc, by_address: dict[str, list[Watch]], start: int, end: int
) -> list[dict]:
    blocks = await gather_limited([rpc.get_block(n) for n in range(start, end + 1)])
    candidates = []
    for number, block in zip(range(start, end + 1), blocks, strict=True):
        if block is None:  # a lagging provider: try again later rather than skip the block
            raise RuntimeError(f"block {number} is not available yet")
        for tx in block.get("transactions", []):
            sender, recipient = tx["from"].lower(), (tx["to"] or "").lower()
            amount = hex_to_int(tx["value"])
            if amount and (sender in by_address or recipient in by_address):
                candidates.append((number, tx, sender, recipient, amount))

    # A reverted transaction moved no value, and only the receipt says so.
    succeeded = await gather_limited([rpc.tx_succeeded(c[1]["hash"]) for c in candidates], 8)
    found = []
    for (number, tx, sender, recipient, amount), ok in zip(candidates, succeeded, strict=True):
        if not ok:
            continue
        matched = {w.id: w for a in (sender, recipient) for w in by_address.get(a, [])}
        found.append(
            {
                "kind": "native",
                "token": None,
                "from": sender,
                "to": recipient or None,
                "amount": amount,
                "tx": tx["hash"],
                "log_index": -1,
                "block": number,
                "watches": list(matched.values()),
            }
        )
    return found


async def run_chain(
    sessions: async_sessionmaker[AsyncSession], chain: Chain, rpc: ChainRpc
) -> None:
    """Scans one chain forever. A failing provider slows this chain down, never the others."""
    state = ScanState(max_range=chain.max_range)
    delay = chain.poll_seconds
    while True:
        try:
            await scan_once(sessions, chain, rpc, state)
            delay = chain.poll_seconds
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("%s: scan failed", chain.key)
            delay = min(delay * 2, 120)
        await asyncio.sleep(delay)
