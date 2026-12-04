from decimal import Decimal

import pytest
from fakechain import ME, OTHER, STRANGER, USDC, FakeChain
from sqlalchemy import select

from app.chains import CHAINS
from app.db.models import ChainCursor, Event, Token, User, Watch
from app.services.scanner import ScanState, scan_once

CHAIN = CHAINS["ethereum"]  # 3 confirmations, native scanning on
NO_NATIVE = CHAINS["arbitrum"]


@pytest.fixture
async def watch(sessions):
    async with sessions.begin() as session:
        session.add(User(telegram_id=1, full_name="Ann"))
        await session.flush()
        row = Watch(user_id=1, chain_id=CHAIN.chain_id, address=ME, start_block=90)
        session.add(row)
    return row


async def scan(sessions, chain_rpc: FakeChain, chain=CHAIN) -> int:
    return await scan_once(sessions, chain, chain_rpc, ScanState(max_range=chain.max_range))


async def events(sessions) -> list[Event]:
    async with sessions() as session:
        return list((await session.scalars(select(Event).order_by(Event.block_number))).all())


async def test_finds_incoming_and_outgoing_native_transfers(sessions, watch):
    node = FakeChain(head=100)
    node.send(92, OTHER, ME, 5 * 10**18, "0xaaa")
    node.send(94, ME, OTHER, 10**17, "0xbbb")
    node.send(95, STRANGER, OTHER, 10**18, "0xccc")  # not ours

    assert await scan(sessions, node) == 2

    rows = await events(sessions)
    assert [(e.direction, e.counterparty, e.amount, e.kind) for e in rows] == [
        ("in", OTHER, Decimal(5 * 10**18), "native"),
        ("out", OTHER, Decimal(10**17), "native"),
    ]


async def test_failed_transactions_and_zero_value_are_ignored(sessions, watch):
    node = FakeChain()
    node.send(92, OTHER, ME, 10**18, "0xfail")
    node.failed.add("0xfail")
    node.send(93, OTHER, ME, 0, "0xcall")

    assert await scan(sessions, node) == 0


async def test_finds_token_transfers_with_metadata(sessions, watch):
    node = FakeChain()
    node.transfer(93, USDC, OTHER, ME, 2_500_000, "0xt1")
    node.transfer(94, USDC, ME, OTHER, 1_000_000, "0xt2", idx=3)
    node.transfer(95, USDC, STRANGER, OTHER, 7, "0xt3")

    assert await scan(sessions, node) == 2

    rows = await events(sessions)
    assert [(e.direction, e.amount, e.token_address, e.log_index) for e in rows] == [
        ("in", Decimal(2_500_000), USDC, 0),
        ("out", Decimal(1_000_000), USDC, 3),
    ]
    async with sessions() as session:
        token = await session.get(Token, (CHAIN.chain_id, USDC))
    assert (token.symbol, token.decimals) == ("USDC", 6)


async def test_nft_transfers_are_not_reported(sessions, watch):
    node = FakeChain()
    node.transfer(93, USDC, OTHER, ME, 1, "0xnft")
    node.logs[-1]["topics"].append("0x" + "00" * 32)  # a token id makes it ERC-721

    assert await scan(sessions, node) == 0


async def test_unknown_token_is_stored_without_metadata(sessions, watch):
    node = FakeChain()
    node.transfer(93, "0x" + "bb" * 20, OTHER, ME, 5, "0xodd")

    assert await scan(sessions, node) == 1
    async with sessions() as session:
        token = await session.get(Token, (CHAIN.chain_id, "0x" + "bb" * 20))
    assert (token.symbol, token.decimals) == (None, None)


async def test_waits_for_confirmations(sessions, watch):
    node = FakeChain(head=100)
    node.send(99, OTHER, ME, 10**18, "0xnew")  # only 1 block deep

    assert await scan(sessions, node) == 0
    node.head = 102  # now 3 deep: safe head is 99
    assert await scan(sessions, node) == 1


async def test_rescanning_never_duplicates_and_resumes_from_the_cursor(sessions, watch):
    node = FakeChain()
    node.send(92, OTHER, ME, 10**18, "0xaaa")
    await scan(sessions, node)
    node.blocks_read.clear()

    assert await scan(sessions, node) == 0  # nothing new
    assert node.blocks_read == []  # and nothing was read again

    async with sessions.begin() as session:  # a restart that lost the cursor
        await session.execute(ChainCursor.__table__.delete())
    assert await scan(sessions, node) == 0  # the same event is not stored twice
    assert len(await events(sessions)) == 1


async def test_ignores_events_before_the_watch_was_added(sessions, watch):
    node = FakeChain()
    node.send(85, OTHER, ME, 10**18, "0xold")  # start_block is 90

    assert await scan(sessions, node) == 0


async def test_paused_watches_are_not_scanned(sessions, watch):
    async with sessions.begin() as session:
        (await session.get(Watch, watch.id)).paused = True
    node = FakeChain()
    node.send(92, OTHER, ME, 10**18, "0xaaa")

    assert await scan(sessions, node) == 0
    assert node.blocks_read == [] and node.log_calls == []


async def test_shrinks_the_log_range_when_the_provider_refuses_it(sessions, watch):
    node = FakeChain(max_log_range=1)  # like a public node that serves one block per query
    node.transfer(93, USDC, OTHER, ME, 9, "0xt")
    state = ScanState(max_range=25)

    assert await scan_once(sessions, CHAIN, node, state) == 1
    assert state.max_range == 1


async def test_chains_without_native_scanning_read_tokens_only(sessions):
    async with sessions.begin() as session:
        session.add(User(telegram_id=1, full_name="Ann"))
        await session.flush()
        session.add(Watch(user_id=1, chain_id=NO_NATIVE.chain_id, address=ME, start_block=90))
    node = FakeChain(head=130)  # this chain waits for 20 confirmations
    node.send(92, OTHER, ME, 10**18, "0xaaa")
    node.transfer(93, USDC, OTHER, ME, 4, "0xt")

    assert await scan(sessions, node, NO_NATIVE) == 1
    assert node.blocks_read == []


async def test_two_users_watching_one_address_each_get_an_event(sessions, watch):
    async with sessions.begin() as session:
        session.add(User(telegram_id=2, full_name="Bob"))
        await session.flush()
        session.add(Watch(user_id=2, chain_id=CHAIN.chain_id, address=ME, start_block=90))
    node = FakeChain()
    node.send(92, OTHER, ME, 10**18, "0xaaa")

    assert await scan(sessions, node) == 2


async def test_self_transfer_is_one_event(sessions, watch):
    node = FakeChain()
    node.send(92, ME, ME, 10**18, "0xself")

    await scan(sessions, node)

    assert [e.direction for e in await events(sessions)] == ["self"]


async def test_a_new_watch_reports_only_what_happens_after_it_was_added(sessions):
    async with sessions.begin() as session:
        session.add(User(telegram_id=1, full_name="Ann"))
        await session.flush()
        session.add(Watch(user_id=1, chain_id=CHAIN.chain_id, address=ME))  # start_block unset
    node = FakeChain(head=1000)
    node.send(500, OTHER, ME, 10**18, "0xold")  # history must not be replayed
    node.send(990, OTHER, ME, 10**18, "0xrecent")  # before the safe head: also history
    assert await scan(sessions, node) == 0
    assert node.blocks_read == []  # and none of it was even read

    node.head = 1010
    node.send(1005, OTHER, ME, 5 * 10**18, "0xnew")
    assert await scan(sessions, node) == 1
    assert [e.tx_hash for e in await events(sessions)] == ["0xnew"]


async def test_zero_value_token_transfers_are_ignored(sessions, watch):
    node = FakeChain()
    node.transfer(93, USDC, OTHER, ME, 0, "0xpoison")  # how address poisoning begins
    node.transfer(94, USDC, OTHER, ME, 1, "0xreal")

    assert await scan(sessions, node) == 1
    assert [e.tx_hash for e in await events(sessions)] == ["0xreal"]


MAX_UINT = 2**256 - 1


async def test_approvals_granted_by_the_wallet_are_found(sessions, watch):
    node = FakeChain()
    node.approve(93, USDC, ME, OTHER, 500_000, "0xlimited")
    node.approve(94, USDC, ME, OTHER, MAX_UINT, "0xunlimited")
    node.approve(95, USDC, ME, OTHER, 0, "0xrevoked")  # zero is a revocation, not noise
    node.approve(96, USDC, STRANGER, OTHER, 5, "0xnotours")

    assert await scan(sessions, node) == 3

    rows = await events(sessions)
    assert [(e.kind, e.direction, e.counterparty, int(e.amount)) for e in rows] == [
        ("approval", "out", OTHER, 500_000),
        ("approval", "out", OTHER, MAX_UINT),
        ("approval", "out", OTHER, 0),
    ]
    assert {e.token_address for e in rows} == {USDC}


async def test_nft_approvals_are_not_reported(sessions, watch):
    node = FakeChain()
    node.approve(93, USDC, ME, OTHER, 7, "0xnft")
    node.logs[-1]["topics"].append("0x" + "00" * 32)  # an ERC-721 approval carries a token id

    assert await scan(sessions, node) == 0


async def test_approvals_are_found_on_chains_without_native_scanning(sessions):
    async with sessions.begin() as session:
        session.add(User(telegram_id=1, full_name="Ann"))
        await session.flush()
        session.add(Watch(user_id=1, chain_id=NO_NATIVE.chain_id, address=ME, start_block=90))
    node = FakeChain(head=130)
    node.approve(93, USDC, ME, OTHER, 1, "0xa")

    assert await scan(sessions, node, NO_NATIVE) == 1
