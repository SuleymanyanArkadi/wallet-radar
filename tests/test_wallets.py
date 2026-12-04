from chatter import ANN, DISPATCHER, Chatter, alerts, buttons, edited
from sqlalchemy import select

from app.chains import CHAINS
from app.db.models import Event, Watch
from app.services.wallets import MAX_WALLETS

ADDRESS = "0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAed"


async def watches(sessions) -> list[tuple[str, str | None, bool]]:
    async with sessions() as session:
        rows = await session.scalars(select(Watch).order_by(Watch.chain_id))
        return [(CHAINS_BY_ID[w.chain_id], w.label, w.paused) for w in rows]


CHAINS_BY_ID = {c.chain_id: c.key for c in CHAINS.values()}


async def start_chat(sessions) -> Chatter:
    DISPATCHER["sessions"] = sessions
    return Chatter()


async def test_watch_adds_the_wallet_on_the_main_networks(sessions):
    chat = await start_chat(sessions)

    reply = await chat.say(f"/watch {ADDRESS} Treasury")

    assert "<b>Treasury</b>" in reply.text and ADDRESS in reply.text
    assert sorted(key for key, _, _ in await watches(sessions)) == sorted(
        ["ethereum", "base", "polygon", "bsc", "arbitrum"]
    )
    assert all(label == "Treasury" for _, label, _ in await watches(sessions))
    marks = buttons(reply)
    assert "✅ Ethereum" in marks and "▫️ Sepolia (testnet)" in marks
    assert "✅ Arbitrum (tokens)" in marks  # honest about what is read there


async def test_watch_rejects_bad_input_and_explains_usage(sessions):
    chat = await start_chat(sessions)

    assert "/watch 0x" in (await chat.say("/watch")).text
    bad = await chat.say("/watch 0x1234")
    assert "valid address" in bad.text
    assert await watches(sessions) == []


async def test_watching_again_only_renames(sessions):
    chat = await start_chat(sessions)
    await chat.say(f"/watch {ADDRESS.lower()} Old")

    await chat.say(f"/watch {ADDRESS} New name")

    rows = await watches(sessions)
    assert len(rows) == 5 and {label for _, label, _ in rows} == {"New name"}


async def test_wallet_limit(sessions):
    chat = await start_chat(sessions)
    for i in range(MAX_WALLETS):
        await chat.say(f"/watch 0x{i + 1:040x}")

    reply = await chat.say(f"/watch 0x{99:040x}")

    assert "up to 10 wallets" in reply.text


async def test_labels_are_escaped_in_html_messages(sessions):
    chat = await start_chat(sessions)

    reply = await chat.say(f"/watch {ADDRESS} <b>x</b>")

    assert "&lt;b&gt;x&lt;/b&gt;" in reply.text


async def test_networks_can_be_switched_but_not_all_off(sessions):
    chat = await start_chat(sessions)
    reply = await chat.say(f"/watch {ADDRESS}")

    off = edited(await chat.tap(buttons(reply)["✅ Base"]))
    assert "▫️ Base" in buttons(off)
    on = edited(await chat.tap(buttons(off)["▫️ Sepolia (testnet)"]))
    assert "✅ Sepolia (testnet)" in buttons(on)
    assert "base" not in {key for key, _, _ in await watches(sessions)}

    # Switch everything off except one: the last one refuses.
    screen = on
    for name in ("Ethereum", "Polygon", "BNB Chain (tokens)", "Arbitrum (tokens)"):
        screen = edited(await chat.tap(buttons(screen)[f"✅ {name}"]))
    sent = await chat.tap(buttons(screen)["✅ Sepolia (testnet)"])
    assert alerts(sent) == ["Keep at least one network, or remove the wallet."]
    assert [key for key, _, _ in await watches(sessions)] == ["sepolia"]


async def test_pause_drops_pending_events_and_resume_starts_fresh(sessions):
    chat = await start_chat(sessions)
    reply = await chat.say(f"/watch {ADDRESS}")
    async with sessions.begin() as session:
        watch = (await session.scalars(select(Watch).limit(1))).one()
        watch.start_block = 500
        session.add(
            Event(
                watch_id=watch.id,
                chain_id=watch.chain_id,
                kind="native",
                direction="in",
                amount=1,
                tx_hash="0x1",
                log_index=-1,
                block_number=501,
            )
        )

    paused = edited(await chat.tap(buttons(reply)["⏸ Pause"]))

    assert "paused" in paused.text and "▶️ Resume" in buttons(paused)
    async with sessions() as session:
        assert (await session.scalars(select(Event.notified_at))).one() is not None
    resumed = edited(await chat.tap(buttons(paused)["▶️ Resume"]))
    assert "watching" in resumed.text
    async with sessions() as session:
        assert {w.start_block for w in await session.scalars(select(Watch))} == {0}


async def test_remove_asks_first_and_other_users_cannot_touch_a_wallet(sessions):
    chat = await start_chat(sessions)
    reply = await chat.say(f"/watch {ADDRESS}")
    stranger = ANN.model_copy(update={"id": 77})

    await chat.tap(buttons(reply)["🗑 Remove"], stranger)  # not their wallet
    assert len(await watches(sessions)) == 5

    confirm = edited(await chat.tap(buttons(reply)["🗑 Remove"]))
    assert len(await watches(sessions)) == 5  # asked, nothing happened yet
    await chat.tap(buttons(confirm)["Yes, remove"])
    assert await watches(sessions) == []


async def test_wallets_lists_and_opens_a_wallet(sessions):
    chat = await start_chat(sessions)
    assert "not watching any wallets" in (await chat.say("/wallets")).text
    await chat.say(f"/watch {ADDRESS} Treasury")

    listing = await chat.say("/wallets")
    assert "1 wallet" in listing.text
    card = edited(await chat.tap(buttons(listing)["Treasury"]))
    assert ADDRESS in card.text


async def test_filters_are_set_from_the_card_and_survive_network_changes(sessions):
    chat = await start_chat(sessions)
    reply = await chat.say(f"/watch {ADDRESS}")
    assert "Minimum: off" in reply.text and "Unrecognized tokens: hidden" in reply.text

    card = edited(await chat.tap(buttons(reply)["💲 Minimum: off"]))
    assert "💲 Minimum: $1" in buttons(card)
    card = edited(await chat.tap(buttons(card)["💲 Minimum: $1"]))
    assert "transfers under $10 are skipped" in card.text
    card = edited(await chat.tap(buttons(card)["🪙 Unrecognized tokens: hidden"]))
    assert "🪙 Unrecognized tokens: shown" in buttons(card)

    card = edited(await chat.tap(buttons(card)["▫️ Sepolia (testnet)"]))  # a new network
    async with sessions() as session:
        rows = (await session.scalars(select(Watch))).all()
    assert {(w.min_usd, w.hide_unknown) for w in rows} == {(10, False)}

    for _ in range(3):  # $100, $1,000, then off again
        card = edited(
            await chat.tap(buttons(card)[next(b for b in buttons(card) if "Minimum" in b)])
        )
    assert "💲 Minimum: off" in buttons(card)
