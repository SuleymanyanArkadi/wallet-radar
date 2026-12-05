from decimal import Decimal

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.exceptions import TelegramForbiddenError
from aiogram.methods import SendMessage
from sqlalchemy import select

from app.db.models import Event, Token, User, Watch
from app.services.format import describe, format_amount
from app.services.notifier import MAX_INDIVIDUAL, deliver_pending
from app.services.prices import PriceFeed

ME = "0x" + "11" * 20
OTHER = "0x" + "22" * 20
USDC = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"  # the real one, so it is "known"


class FakeTelegram(BaseSession):
    def __init__(self, fail_with=None) -> None:
        super().__init__()
        self.sent: list[SendMessage] = []
        self.fail_with = fail_with

    async def make_request(self, bot, method, timeout=None):  # noqa: ASYNC109 (aiogram API)
        if self.fail_with:
            raise self.fail_with
        self.sent.append(method)
        return True

    async def stream_content(self, *args, **kwargs):
        yield b""

    async def close(self) -> None:
        pass


def bot_with(session: FakeTelegram) -> Bot:
    return Bot("123456:TEST", session=session)


async def add_events(sessions, count=1, kind="native", token=None, **kw) -> Watch:
    async with sessions.begin() as session:
        session.add(User(telegram_id=1, full_name="Ann"))
        await session.flush()
        watch = Watch(user_id=1, chain_id=1, address=ME, label="Treasury", start_block=1)
        session.add(watch)
        await session.flush()
        session.add(Token(chain_id=1, address=USDC, symbol="USDC", decimals=6))
        for i in range(count):
            session.add(
                Event(
                    watch_id=watch.id,
                    chain_id=1,
                    kind=kind,
                    direction=kw.get("direction", "in"),
                    token_address=token,
                    counterparty=OTHER,
                    amount=kw.get("amount", 10**18),
                    tx_hash=f"0x{i:064x}",
                    log_index=-1 if kind == "native" else i,
                    block_number=5,
                )
            )
    return watch


async def pending(sessions) -> int:
    async with sessions() as session:
        return len((await session.scalars(select(Event).where(Event.notified_at.is_(None)))).all())


def test_amounts():
    assert format_amount(10**18, 18) == "1"
    assert format_amount(2_500_000, 6) == "2.5"
    assert format_amount(1234567 * 10**18, 18) == "1,234,567"
    assert format_amount(760670000000000, 18) == "0.000761"
    assert format_amount(1, 18) == "under 0.000001"
    assert format_amount(0, 6) == "0"
    assert format_amount(2**256 - 1, 0).startswith("115,792,089,237,316,195")  # spam tokens


async def test_a_native_transfer_is_delivered_once(sessions):
    await add_events(sessions)
    telegram = FakeTelegram()

    assert await deliver_pending(bot_with(telegram), sessions) == 1
    assert await deliver_pending(bot_with(telegram), sessions) == 0

    (message,) = telegram.sent
    assert message.chat_id == 1
    assert "Received 1 ETH" in message.text
    assert "Treasury (0x1111…1111)" in message.text
    assert "https://etherscan.io/tx/0x" in message.text


async def test_token_transfers_use_the_token_symbol_and_decimals(sessions):
    await add_events(sessions, kind="erc20", token=USDC, amount=2_500_000)
    telegram = FakeTelegram()

    await deliver_pending(bot_with(telegram), sessions)

    assert "Received 2.5 USDC" in telegram.sent[0].text
    assert "Not a well-known token" not in telegram.sent[0].text


async def test_unknown_tokens_get_a_warning(sessions):
    watch = await add_events(sessions, kind="erc20", token="0x" + "bb" * 20, amount=5)
    async with sessions() as session:
        event = (await session.scalars(select(Event))).one()
    text = describe(event, watch, None)

    assert "unrecognized token" in text and "⚠️ Not a well-known token" in text


async def test_a_flood_is_summarized(sessions):
    await add_events(sessions, count=MAX_INDIVIDUAL + 15)
    telegram = FakeTelegram()

    await deliver_pending(bot_with(telegram), sessions)

    assert len(telegram.sent) == MAX_INDIVIDUAL + 1
    assert "and 15 more transfers" in telegram.sent[-1].text
    assert await pending(sessions) == 0


async def test_a_failed_send_is_retried_later(sessions):
    from aiogram.exceptions import TelegramNetworkError
    from aiogram.methods import GetMe

    await add_events(sessions)
    broken = FakeTelegram(fail_with=TelegramNetworkError(GetMe(), "connection reset"))

    assert await deliver_pending(bot_with(broken), sessions) == 0
    assert await pending(sessions) == 1  # still waiting

    assert await deliver_pending(bot_with(FakeTelegram()), sessions) == 1
    assert await pending(sessions) == 0


async def test_a_user_who_blocked_the_bot_is_paused_and_not_retried(sessions):
    await add_events(sessions, count=3)
    blocked = FakeTelegram(
        fail_with=TelegramForbiddenError(SendMessage(chat_id=1, text="x"), "bot was blocked")
    )

    await deliver_pending(bot_with(blocked), sessions)

    assert await pending(sessions) == 0
    async with sessions() as session:
        assert (await session.scalars(select(Watch.paused))).one() is True


async def test_paused_wallets_get_nothing(sessions):
    watch = await add_events(sessions)
    async with sessions.begin() as session:
        (await session.get(Watch, watch.id)).paused = True
    telegram = FakeTelegram()

    assert await deliver_pending(bot_with(telegram), sessions) == 0


FAKE_PRICES = PriceFeed(fetch=lambda: _prices({"ethereum": Decimal(2000)}))


async def _prices(table):
    return table


async def configure(sessions, **values) -> None:
    async with sessions.begin() as session:
        for watch in await session.scalars(select(Watch)):
            for key, value in values.items():
                setattr(watch, key, value)


async def suppressed(sessions) -> list[bool]:
    async with sessions() as session:
        return list(await session.scalars(select(Event.suppressed).order_by(Event.id)))


async def test_unrecognized_tokens_are_hidden_by_default_and_can_be_shown(sessions):
    await add_events(sessions, kind="erc20", token="0x" + "bb" * 20, amount=5)
    telegram = FakeTelegram()

    assert await deliver_pending(bot_with(telegram), sessions, FAKE_PRICES) == 0
    assert await suppressed(sessions) == [True]  # kept in the table, never sent
    assert await pending(sessions) == 0

    async with sessions.begin() as session:  # a later event, after the user allows them
        watch = (await session.scalars(select(Watch))).one()
        watch.hide_unknown = False
        session.add(
            Event(
                watch_id=watch.id,
                chain_id=1,
                kind="erc20",
                direction="in",
                token_address="0x" + "bb" * 20,
                amount=7,
                tx_hash="0xzz",
                log_index=9,
                block_number=6,
            )
        )
    assert await deliver_pending(bot_with(telegram), sessions, FAKE_PRICES) == 1
    assert "Not a well-known token" in telegram.sent[0].text


async def test_minimum_skips_small_native_and_stablecoin_transfers(sessions):
    await add_events(sessions, count=2, amount=10**15)  # 0.001 ETH = $2
    await configure(sessions, min_usd=Decimal(10))
    telegram = FakeTelegram()

    assert await deliver_pending(bot_with(telegram), sessions, FAKE_PRICES) == 0
    assert await suppressed(sessions) == [True, True]

    async with sessions.begin() as session:
        watch = (await session.scalars(select(Watch))).one()
        session.add_all(
            [
                Event(  # $9.99 in USDC: below the minimum
                    watch_id=watch.id,
                    chain_id=1,
                    kind="erc20",
                    direction="in",
                    token_address=USDC,
                    amount=9_990_000,
                    tx_hash="0xa",
                    log_index=1,
                    block_number=7,
                ),
                Event(  # $10.01: sent
                    watch_id=watch.id,
                    chain_id=1,
                    kind="erc20",
                    direction="in",
                    token_address=USDC,
                    amount=10_010_000,
                    tx_hash="0xb",
                    log_index=2,
                    block_number=7,
                ),
            ]
        )
    assert await deliver_pending(bot_with(telegram), sessions, FAKE_PRICES) == 1
    assert "10.01 USDC" in telegram.sent[0].text


async def test_when_no_price_is_available_the_transfer_is_still_sent(sessions):
    await add_events(sessions, amount=10**15)
    await configure(sessions, min_usd=Decimal(1000))

    async def down():
        raise OSError("no network")

    telegram = FakeTelegram()
    assert await deliver_pending(bot_with(telegram), sessions, PriceFeed(fetch=down)) == 1


async def test_price_feed_caches_and_survives_failures():
    calls = []

    async def fetch():
        calls.append(1)
        return {"ethereum": Decimal(1500)}

    feed = PriceFeed(fetch=fetch)
    assert await feed.usd("ethereum") == Decimal(1500)
    assert await feed.usd("ethereum") == Decimal(1500)
    assert await feed.usd("usd") == Decimal(1)
    assert await feed.usd(None) is None
    assert len(calls) == 1


async def add_approval(sessions, amount, token=USDC, **watch_options):
    watch = await add_events(sessions, count=0)
    async with sessions.begin() as session:
        for key, value in watch_options.items():
            setattr(await session.get(Watch, watch.id), key, value)
        session.add(
            Event(
                watch_id=watch.id,
                chain_id=1,
                kind="approval",
                direction="out",
                token_address=token,
                counterparty=OTHER,
                amount=amount,
                tx_hash="0xap",
                log_index=4,
                block_number=8,
            )
        )
    return watch


async def test_an_unlimited_approval_is_flagged_and_links_to_a_review_page(sessions):
    await add_approval(sessions, 2**256 - 1)
    telegram = FakeTelegram()

    await deliver_pending(bot_with(telegram), sessions, FAKE_PRICES)

    text = telegram.sent[0].text
    assert "⚠️ Unlimited approval granted" in text
    assert "Allowance: unlimited" in text
    assert "can move all your USDC" in text
    assert (
        "https://revoke.cash/address/0x1111111111111111111111111111111111111111?chainId=1" in text
    )


async def test_a_limited_approval_shows_the_amount(sessions):
    await add_approval(sessions, 250_000_000)
    telegram = FakeTelegram()

    await deliver_pending(bot_with(telegram), sessions, FAKE_PRICES)

    text = telegram.sent[0].text
    assert "🔓 Approval granted" in text and "Allowance: 250 USDC" in text
    assert "can move all" not in text


async def test_a_revocation_is_reported_without_a_warning(sessions):
    await add_approval(sessions, 0)
    telegram = FakeTelegram()

    await deliver_pending(bot_with(telegram), sessions, FAKE_PRICES)

    text = telegram.sent[0].text
    assert "🔒 Approval revoked" in text and "Allowance" not in text


async def test_approvals_ignore_the_dust_and_unknown_token_filters(sessions):
    # The owner granted it, so it is never spam: even a minimum and hidden tokens do not apply.
    await add_approval(
        sessions, 5, token="0x" + "bb" * 20, min_usd=Decimal(1000), hide_unknown=True
    )
    telegram = FakeTelegram()

    assert await deliver_pending(bot_with(telegram), sessions, FAKE_PRICES) == 1
    assert "Not a well-known token" in telegram.sent[0].text


async def test_a_tiny_transfer_is_still_valid_html(sessions):
    # "<0.000001" once broke the message: Telegram read it as a tag and refused it.
    await add_events(sessions, amount=5)
    telegram = FakeTelegram()

    await deliver_pending(bot_with(telegram), sessions, FAKE_PRICES)

    assert "under 0.000001 ETH" in telegram.sent[0].text
    assert "<0." not in telegram.sent[0].text
