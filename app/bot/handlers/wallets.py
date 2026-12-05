import logging
from html import escape

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot import keyboards
from app.chains import CHAINS
from app.db.users import upsert_user
from app.services import balances, wallets
from app.services.addresses import checksummed, parse_address
from app.services.prices import PriceFeed
from app.services.scanner import ChainRpc
from app.services.wallets import Wallet

log = logging.getLogger(__name__)
router = Router()
router.message.filter(F.chat.type == "private")
router.callback_query.filter(F.message.chat.type == "private")

MAX_LABEL = 40
USAGE = (
    "Send a wallet address to watch it, optionally with a name:\n"
    "/watch 0x… Treasury\n\n"
    "/balance shows what a wallet holds.\n\n"
    "It is watched on Ethereum, Base, Polygon, BNB Chain and Arbitrum. "
    "You can change the networks afterwards."
)


def card_text(wallet: Wallet, note: str = "") -> str:
    title = escape(wallet.label) if wallet.label else "Wallet"
    status = "⏸ paused" if wallet.paused else "👀 watching"
    minimum = f"transfers under ${wallet.min_usd:,.0f} are skipped" if wallet.min_usd > 0 else "off"
    lines = [
        f"<b>{title}</b>",
        f"<code>{checksummed(wallet.address)}</code>",
        f"Status: {status}",
        f"Minimum: {minimum}",
        "Unrecognized tokens: " + ("hidden" if wallet.hide_unknown else "shown"),
    ]
    if note:
        lines.append(note)
    lines.append("Tap a network to switch it on or off.")
    return "\n".join(lines)


def list_text(items: list[Wallet]) -> str:
    if not items:
        return "You are not watching any wallets yet.\n\n" + USAGE
    return f"You are watching {len(items)} wallet(s). Tap one to manage it."


@router.message(Command("watch"))
async def watch(
    message: Message, command: CommandObject, sessions: async_sessionmaker[AsyncSession]
) -> None:
    user = message.from_user
    parts = (command.args or "").split(maxsplit=1)
    if user is None or not parts:
        await message.answer(USAGE, parse_mode=None)
        return
    address = parse_address(parts[0])
    if address is None:
        await message.answer(
            "That does not look like a valid address. It starts with 0x and has 40 hex "
            "characters. If it has capital letters, the capitalization must be correct.",
            parse_mode=None,
        )
        return
    label = parts[1].strip()[:MAX_LABEL] if len(parts) > 1 else None
    try:
        async with sessions.begin() as session:
            await upsert_user(session, user.id, user.full_name, user.username)
            wallet = await wallets.add_wallet(session, user.id, address, label)
    except wallets.WalletLimit:
        await message.answer(
            f"You can watch up to {wallets.MAX_WALLETS} wallets. Remove one with /wallets first.",
            parse_mode=None,
        )
        return
    await message.answer(
        card_text(wallet, "You will get a message for every new transfer."),
        parse_mode="HTML",
        reply_markup=keyboards.wallet_card(wallet),
    )


@router.message(Command("wallets"))
async def wallet_list(message: Message, sessions: async_sessionmaker[AsyncSession]) -> None:
    if message.from_user is None:
        return
    async with sessions() as session:
        items = await wallets.list_wallets(session, message.from_user.id)
    await message.answer(
        list_text(items), parse_mode=None, reply_markup=keyboards.wallet_list(items)
    )


async def _show(callback: CallbackQuery, text: str, markup: InlineKeyboardMarkup | None) -> None:
    if isinstance(callback.message, Message):
        try:
            await callback.message.edit_text(text, parse_mode="HTML", reply_markup=markup)
        except TelegramBadRequest:
            pass  # the screen is already what was asked for


async def _card(callback: CallbackQuery, sessions, address: str, note: str = "") -> None:
    async with sessions() as session:
        wallet = await wallets.get_wallet(session, callback.from_user.id, address)
    if wallet is None:
        await _show(callback, "That wallet is no longer in your list.", None)
    else:
        await _show(callback, card_text(wallet, note), keyboards.wallet_card(wallet))
    await callback.answer()


@router.callback_query(F.data == "wl")
async def back_to_list(callback: CallbackQuery, sessions: async_sessionmaker[AsyncSession]) -> None:
    async with sessions() as session:
        items = await wallets.list_wallets(session, callback.from_user.id)
    await _show(callback, escape(list_text(items)), keyboards.wallet_list(items))
    await callback.answer()


@router.callback_query(F.data.startswith("w:"))
async def open_wallet(callback: CallbackQuery, sessions: async_sessionmaker[AsyncSession]) -> None:
    _, address, _ = keyboards.parse(callback.data or "")
    await _card(callback, sessions, address)


@router.callback_query(F.data.startswith("tg:"))
async def toggle_chain(callback: CallbackQuery, sessions: async_sessionmaker[AsyncSession]) -> None:
    _, address, key = keyboards.parse(callback.data or "")
    chain = CHAINS.get(key)
    if chain is None:
        await callback.answer()
        return
    async with sessions.begin() as session:
        state = await wallets.toggle_chain(session, callback.from_user.id, address, chain.chain_id)
    if state is None:
        await callback.answer("Keep at least one network, or remove the wallet.", show_alert=True)
        return
    await _card(callback, sessions, address)


@router.callback_query(F.data.startswith("ps:"))
async def toggle_pause(callback: CallbackQuery, sessions: async_sessionmaker[AsyncSession]) -> None:
    _, address, _ = keyboards.parse(callback.data or "")
    async with sessions.begin() as session:
        wallet = await wallets.get_wallet(session, callback.from_user.id, address)
        if wallet:
            await wallets.set_paused(session, callback.from_user.id, address, not wallet.paused)
    await _card(callback, sessions, address)


@router.callback_query(F.data.startswith("mn:"))
async def cycle_minimum(
    callback: CallbackQuery, sessions: async_sessionmaker[AsyncSession]
) -> None:
    _, address, _ = keyboards.parse(callback.data or "")
    async with sessions.begin() as session:
        await wallets.cycle_minimum(session, callback.from_user.id, address)
    await _card(callback, sessions, address)


@router.callback_query(F.data.startswith("uk:"))
async def toggle_unknown(
    callback: CallbackQuery, sessions: async_sessionmaker[AsyncSession]
) -> None:
    _, address, _ = keyboards.parse(callback.data or "")
    async with sessions.begin() as session:
        await wallets.toggle_unknown(session, callback.from_user.id, address)
    await _card(callback, sessions, address)


@router.callback_query(F.data.startswith("bl:"))
async def balance_button(
    callback: CallbackQuery,
    sessions: async_sessionmaker[AsyncSession],
    rpcs: dict[str, ChainRpc],
    prices: PriceFeed,
) -> None:
    _, address, _ = keyboards.parse(callback.data or "")
    await callback.answer("Reading balances…")
    if isinstance(callback.message, Message):
        await _send_balance(
            callback.message, callback.from_user.id, address, sessions, rpcs, prices
        )


@router.message(Command("balance"))
async def balance(
    message: Message,
    command: CommandObject,
    sessions: async_sessionmaker[AsyncSession],
    rpcs: dict[str, ChainRpc],
    prices: PriceFeed,
) -> None:
    if message.from_user is None:
        return
    user_id = message.from_user.id
    async with sessions() as session:
        items = await wallets.list_wallets(session, user_id)
    if not items:
        await message.answer(list_text(items), parse_mode=None)
        return
    wanted = (command.args or "").strip()
    if wanted:
        address = parse_address(wanted)
        match = [
            w
            for w in items
            if w.address == address or (w.label and w.label.lower() == wanted.lower())
        ]
        if not match:
            await message.answer("I am not watching that wallet. See /wallets.", parse_mode=None)
            return
        items = match
    if len(items) > 1:
        buttons = keyboards.balance_choice(items)
        await message.answer("Which wallet?", parse_mode=None, reply_markup=buttons)
        return
    await _send_balance(message, user_id, items[0].address, sessions, rpcs, prices)


async def _send_balance(
    message: Message,
    user_id: int,
    address: str,
    sessions: async_sessionmaker[AsyncSession],
    rpcs: dict[str, ChainRpc],
    prices: PriceFeed,
) -> None:
    async with sessions() as session:
        wallet = await wallets.get_wallet(session, user_id, address)
    if wallet is None:
        await message.answer("That wallet is no longer in your list.", parse_mode=None)
        return
    waiting = await message.answer("Reading balances…", parse_mode=None)
    try:
        results = await balances.wallet_balances(rpcs, wallet)
        text = await balances.render(wallet, results, prices)
        await waiting.edit_text(text, parse_mode="HTML")
    except Exception:
        log.exception("balance for %s failed", address)
        await waiting.edit_text(
            "Could not read the balances right now. Please try again in a minute.", parse_mode=None
        )


@router.callback_query(F.data.startswith("rm:"))
async def ask_removal(callback: CallbackQuery) -> None:
    _, address, _ = keyboards.parse(callback.data or "")
    await _show(
        callback,
        f"Stop watching <code>{checksummed(address)}</code>?",
        keyboards.confirm_removal(address),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("rmy:"))
async def remove(callback: CallbackQuery, sessions: async_sessionmaker[AsyncSession]) -> None:
    _, address, _ = keyboards.parse(callback.data or "")
    async with sessions.begin() as session:
        await wallets.remove_wallet(session, callback.from_user.id, address)
    await _show(callback, "Removed. Use /wallets to see what is left.", None)
    await callback.answer()
