from aiogram import Dispatcher
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot.handlers import start, wallets


def build_dispatcher(sessions: async_sessionmaker[AsyncSession] | None) -> Dispatcher:
    dispatcher = Dispatcher(sessions=sessions)
    dispatcher.include_routers(start.router, wallets.router)
    return dispatcher
