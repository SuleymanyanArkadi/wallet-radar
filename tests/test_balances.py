from decimal import Decimal

from chatter import DISPATCHER, Chatter, edited
from fakechain import ME, FakeChain

from app.services import balances
from app.services.prices import PriceFeed
from app.services.wallets import Wallet

ETH_USDC = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
WALLET = Wallet(ME, "Treasury", False, chain_ids={1, 8453, 42161})


async def prices_table():
    return {"ethereum": Decimal(2000)}


PRICES = PriceFeed(fetch=prices_table)


def nodes(**broken) -> dict[str, FakeChain]:
    ethereum, base, arbitrum = FakeChain(), FakeChain(), FakeChain()
    ethereum.balances[ME] = 3 * 10**18
    ethereum.token_balances[(ETH_USDC, ME)] = 2_500_000_000  # 2,500 USDC
    base.balances[ME] = 5 * 10**17
    arbitrum.broken = "arbitrum" in broken
    return {"ethereum": ethereum, "base": base, "arbitrum": arbitrum}


async def test_balances_list_each_network_and_a_total():
    results = await balances.wallet_balances(nodes(), WALLET)
    text = await balances.render(WALLET, results, PRICES)

    assert "<b>Ethereum</b>: 3 ETH · 2,500 USDC" in text
    assert "<b>Base</b>: 0.5 ETH" in text
    assert "<b>Arbitrum</b>: nothing found" in text
    assert "Total ≈ $9,500.00" in text  # 3.5 ETH at $2,000 + 2,500 USDC


async def test_a_failing_network_is_reported_not_hidden():
    results = await balances.wallet_balances(nodes(arbitrum=True), WALLET)
    text = await balances.render(WALLET, results, PRICES)

    assert "<b>Arbitrum</b>: unavailable right now" in text
    assert "some amounts could not be priced" in text
    assert "Total ≈ $9,500.00" in text


async def test_balance_command_for_the_only_wallet(sessions):
    DISPATCHER["sessions"] = sessions
    DISPATCHER["rpcs"] = nodes()
    DISPATCHER["prices"] = PRICES
    chat = Chatter()
    assert "not watching any wallets" in (await chat.say("/balance")).text
    await chat.say(f"/watch {ME} Treasury")

    sent = await chat.tap_command("/balance")

    assert "Reading balances" in sent[0].text
    assert "Treasury" in edited(sent).text and "Total ≈" in edited(sent).text


async def test_balance_asks_which_wallet_when_there_are_several(sessions):
    DISPATCHER["sessions"] = sessions
    DISPATCHER["rpcs"] = nodes()
    DISPATCHER["prices"] = PRICES
    chat = Chatter()
    await chat.say(f"/watch {ME} Treasury")
    await chat.say(f"/watch 0x{5:040x} Spare")

    choice = await chat.say("/balance")
    assert choice.text == "Which wallet?"

    by_label = await chat.tap_command("/balance spare")
    assert "Spare" in edited(by_label).text


async def test_unknown_wallet_in_balance(sessions):
    DISPATCHER["sessions"] = sessions
    DISPATCHER["rpcs"] = nodes()
    chat = Chatter()
    await chat.say(f"/watch {ME}")

    reply = await chat.say(f"/balance 0x{9:040x}")

    assert "not watching that wallet" in reply.text


async def test_dust_balances_do_not_break_the_message():
    node = FakeChain()
    node.balances[ME] = 5  # 5 wei
    text = await balances.render(
        WALLET,
        await balances.wallet_balances({"ethereum": node}, Wallet(ME, None, False, {1})),
        PRICES,
    )

    assert "under 0.000001 ETH" in text and "<0." not in text


async def test_balance_failure_gets_a_friendly_reply(sessions):
    DISPATCHER["sessions"] = sessions

    class Exploding(FakeChain):
        async def get_balance(self, address):
            raise RuntimeError("something unexpected")

    DISPATCHER["rpcs"] = {"ethereum": Exploding()}
    DISPATCHER["prices"] = PRICES
    chat = Chatter()
    await chat.say(f"/watch {ME} Treasury")

    sent = await chat.tap_command("/balance")

    assert "Could not read the balances" in edited(sent).text
