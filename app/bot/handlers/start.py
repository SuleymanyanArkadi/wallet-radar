from aiogram import Router
from aiogram.filters import Command, CommandStart
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.users import upsert_user

router = Router()

HELP = (
    "Wallet Radar watches public EVM wallets. It only reads the blockchain: "
    "it never asks for a private key or seed phrase.\n\n"
    "/watch 0x… [name]: start watching a wallet\n"
    "/wallets: see your wallets, change networks, filters, pause or remove\n"
    "/balance: what a wallet holds on each network\n\n"
    "You get a message for every new transfer of the native coin or of a token, and when "
    "the wallet approves a contract to spend its tokens (unlimited approvals are flagged)."
)


@router.message(CommandStart())
async def start(message: Message, sessions: async_sessionmaker[AsyncSession]) -> None:
    user = message.from_user
    if user is None:
        return
    async with sessions.begin() as session:
        await upsert_user(session, user.id, user.full_name, user.username)
    await message.answer(f"Hi, {user.first_name}!\n\n{HELP}", parse_mode=None)


@router.message(Command("help"))
async def help_(message: Message) -> None:
    await message.answer(HELP, parse_mode=None)
