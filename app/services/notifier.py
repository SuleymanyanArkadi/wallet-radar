"""Delivers stored events to Telegram.

An event is marked as delivered only after Telegram accepted the message, so a crash can
repeat one alert but never lose one. A wallet that produces a flood of events gets the first
few and a one-line summary, which also keeps the bot inside Telegram's rate limits.
"""

import asyncio
import logging
from collections import defaultdict

from aiogram import Bot
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.types import LinkPreviewOptions
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import Event, Token, Watch
from app.services.filters import wanted
from app.services.format import describe
from app.services.prices import PriceFeed

log = logging.getLogger(__name__)

BATCH = 200
MAX_INDIVIDUAL = 10  # messages per user and pass; the rest become one summary


async def _send(bot: Bot, user_id: int, text: str) -> None:
    for attempt in (1, 2):
        try:
            await bot.send_message(
                user_id,
                text,
                parse_mode="HTML",
                link_preview_options=LinkPreviewOptions(is_disabled=True),
            )
            return
        except TelegramRetryAfter as error:
            if attempt == 2:
                raise
            await asyncio.sleep(error.retry_after)


async def _mark(
    sessions: async_sessionmaker[AsyncSession], ids: list[int], suppressed: bool = False
) -> None:
    if ids:
        async with sessions.begin() as session:
            await session.execute(
                update(Event)
                .where(Event.id.in_(ids), Event.notified_at.is_(None))
                .values(notified_at=func.now(), suppressed=suppressed)
            )


async def _user_blocked_the_bot(sessions: async_sessionmaker[AsyncSession], user_id: int) -> None:
    async with sessions.begin() as session:
        mine = select(Watch.id).where(Watch.user_id == user_id)
        await session.execute(
            update(Event)
            .where(Event.watch_id.in_(mine), Event.notified_at.is_(None))
            .values(notified_at=func.now())
        )
        await session.execute(update(Watch).where(Watch.user_id == user_id).values(paused=True))


async def deliver_pending(
    bot: Bot, sessions: async_sessionmaker[AsyncSession], prices: PriceFeed | None = None
) -> int:
    """Sends what is waiting. Returns the number of messages sent."""
    prices = prices or PriceFeed()
    async with sessions() as session:
        rows = (
            await session.execute(
                select(Event, Watch)
                .join(Watch, Watch.id == Event.watch_id)
                .where(Event.notified_at.is_(None), Watch.paused.is_(False))
                .order_by(Event.id)
                .limit(BATCH)
            )
        ).all()
        addresses = {event.token_address for event, _ in rows if event.token_address}
        tokens = {}
        if addresses:
            found = await session.scalars(select(Token).where(Token.address.in_(addresses)))
            tokens = {(t.chain_id, t.address): t for t in found}

    by_user: dict[int, list[tuple[Event, Watch]]] = defaultdict(list)
    held_back = []
    for event, watch in rows:
        if await wanted(event, watch, prices):
            by_user[watch.user_id].append((event, watch))
        else:
            held_back.append(event.id)
    await _mark(sessions, held_back, suppressed=True)

    sent = 0
    for user_id, items in by_user.items():
        shown, rest = items[:MAX_INDIVIDUAL], items[MAX_INDIVIDUAL:]
        try:
            for event, watch in shown:
                token = tokens.get((event.chain_id, event.token_address))
                try:
                    await _send(bot, user_id, describe(event, watch, token))
                except TelegramBadRequest:
                    log.exception("event %d could not be sent; skipping it", event.id)
                await _mark(sessions, [event.id])
                sent += 1
                await asyncio.sleep(0.05)
            if rest:
                text = (
                    f"…and {len(rest)} more transfers on your wallets. "
                    "Use /wallets to pause a wallet that is too noisy."
                )
                await _send(bot, user_id, text)
                await _mark(sessions, [event.id for event, _ in rest])
                sent += 1
        except TelegramForbiddenError:
            log.info("user %d blocked the bot; pausing their wallets", user_id)
            await _user_blocked_the_bot(sessions, user_id)
        except TelegramAPIError as error:
            log.warning("sending to %d failed, will retry: %s", user_id, error)
    return sent


async def run_notifier(
    bot: Bot,
    sessions: async_sessionmaker[AsyncSession],
    prices: PriceFeed | None = None,
    interval: float = 2.0,
) -> None:
    prices = prices or PriceFeed()
    while True:
        try:
            await deliver_pending(bot, sessions, prices)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("delivery pass failed")
        await asyncio.sleep(interval)
