import asyncio
import logging

from aiogram import Bot
from aiogram.types import BotCommand
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.bot.dispatcher import build_dispatcher
from app.chains import CHAINS, rpc_urls
from app.config import Settings
from app.rpc import Rpc
from app.services.notifier import run_notifier
from app.services.prices import PriceFeed
from app.services.scanner import run_chain


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = Settings()
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    bot = Bot(settings.bot_token.get_secret_value())
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    prices = PriceFeed()
    unknown = settings.rpc_urls.keys() - CHAINS.keys()
    if unknown:
        raise SystemExit(f"RPC_URLS names unknown chains: {', '.join(sorted(unknown))}")
    alchemy = settings.alchemy_api_key.get_secret_value() if settings.alchemy_api_key else None
    rpcs = {key: Rpc(rpc_urls(chain, settings.rpc_urls, alchemy)) for key, chain in CHAINS.items()}
    dispatcher = build_dispatcher(sessions, rpcs, prices)
    scanners = [
        asyncio.create_task(run_chain(sessions, chain, rpcs[key])) for key, chain in CHAINS.items()
    ]
    scanners.append(asyncio.create_task(run_notifier(bot, sessions, prices)))
    try:
        await bot.set_my_commands(
            [
                BotCommand(command="watch", description="Watch a wallet: /watch 0x… [name]"),
                BotCommand(command="wallets", description="Your wallets"),
                BotCommand(command="balance", description="What a wallet holds"),
                BotCommand(command="help", description="What this bot does"),
            ]
        )
        await dispatcher.start_polling(bot)
    finally:
        for task in scanners:
            task.cancel()
        await asyncio.gather(*scanners, return_exceptions=True)
        for rpc in rpcs.values():
            await rpc.close()
        await bot.session.close()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
