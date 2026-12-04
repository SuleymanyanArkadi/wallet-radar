from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.chains import CHAINS
from app.services.addresses import short
from app.services.wallets import Wallet

# Callback data is at most 64 bytes: a prefix, the 40 hex digits of the address, a chain key.


def data(action: str, address: str, extra: str = "") -> str:
    return f"{action}:{address[2:]}" + (f":{extra}" if extra else "")


def parse(callback_data: str) -> tuple[str, str, str]:
    action, _, rest = callback_data.partition(":")
    digits, _, extra = rest.partition(":")
    return action, "0x" + digits, extra


def wallet_card(wallet: Wallet) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for key, chain in CHAINS.items():
        mark = "✅" if chain.chain_id in wallet.chain_ids else "▫️"
        tokens_only = " (tokens)" if not chain.scan_native else ""
        builder.button(
            text=f"{mark} {chain.name}{tokens_only}", callback_data=data("tg", wallet.address, key)
        )
    builder.adjust(2)
    minimum = f"${wallet.min_usd:,.0f}" if wallet.min_usd > 0 else "off"
    unknown = "hidden" if wallet.hide_unknown else "shown"
    builder.row(
        InlineKeyboardButton(
            text=f"💲 Minimum: {minimum}", callback_data=data("mn", wallet.address)
        )
    )
    builder.row(
        InlineKeyboardButton(
            text=f"🪙 Unrecognized tokens: {unknown}", callback_data=data("uk", wallet.address)
        )
    )
    builder.row(InlineKeyboardButton(text="💰 Balance", callback_data=data("bl", wallet.address)))
    pause = "▶️ Resume" if wallet.paused else "⏸ Pause"
    builder.row(
        InlineKeyboardButton(text=pause, callback_data=data("ps", wallet.address)),
        InlineKeyboardButton(text="🗑 Remove", callback_data=data("rm", wallet.address)),
    )
    builder.button(text="« All wallets", callback_data="wl")
    return builder.as_markup()


def wallet_list(wallets: list[Wallet]) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for wallet in wallets:
        name = wallet.label or short(wallet.address)
        state = " (paused)" if wallet.paused else ""
        builder.button(text=f"{name}{state}", callback_data=data("w", wallet.address))
    builder.adjust(1)
    return builder.as_markup()


def confirm_removal(address: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="Yes, remove", callback_data=data("rmy", address))
    builder.button(text="Cancel", callback_data=data("w", address))
    return builder.as_markup()


def balance_choice(items: list[Wallet]) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for wallet in items:
        builder.button(
            text=wallet.label or short(wallet.address), callback_data=data("bl", wallet.address)
        )
    builder.adjust(1)
    return builder.as_markup()
