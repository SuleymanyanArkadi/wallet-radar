from aiogram import Dispatcher
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot.handlers import start, wallets
from app.services.prices import PriceFeed
from app.services.scanner import ChainRpc


def build_dispatcher(
    sessions: async_sessionmaker[AsyncSession] | None,
    rpcs: dict[str, ChainRpc] | None = None,
    prices: PriceFeed | None = None,
) -> Dispatcher:
    dispatcher = Dispatcher(sessions=sessions, rpcs=rpcs or {}, prices=prices or PriceFeed())
    dispatcher.include_routers(start.router, wallets.router)
    return dispatcher
