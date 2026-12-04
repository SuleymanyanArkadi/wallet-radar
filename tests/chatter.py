"""Drives the real dispatcher with fake Telegram updates and records what the bot sends."""

from datetime import UTC, datetime

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage
from aiogram.types import CallbackQuery, Chat, Message, Update, User

from app.bot.dispatcher import build_dispatcher

ANN = User(id=42, is_bot=False, first_name="Ann")


class RecordingSession(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.sent = []

    async def make_request(self, bot, method, timeout=None):  # noqa: ASYNC109 (aiogram API)
        self.sent.append(method)
        if isinstance(method, SendMessage):  # handlers may edit the message they just sent
            chat = Chat(id=method.chat_id, type="private")
            reply = Message(message_id=900, date=datetime.now(UTC), chat=chat, text=method.text)
            return reply.as_(bot)
        return True

    async def stream_content(self, *args, **kwargs):
        yield b""

    async def close(self) -> None:
        pass


# Routers can be attached only once, so the dispatcher is shared by the tests.
DISPATCHER = build_dispatcher(None)


class Chatter:
    def __init__(self) -> None:
        self.session = RecordingSession()
        self.bot = Bot("123456:TEST", session=self.session)
        self.updates = 0

    def _message(self, user: User, text: str) -> Message:
        chat = Chat(id=user.id, type="private")
        return Message(message_id=1, date=datetime.now(UTC), chat=chat, from_user=user, text=text)

    async def say(self, text: str, user: User = ANN) -> SendMessage:
        self.updates += 1
        self.session.sent.clear()
        update = Update(update_id=self.updates, message=self._message(user, text))
        await DISPATCHER.feed_update(self.bot, update)
        return next(m for m in self.session.sent if isinstance(m, SendMessage))

    async def tap_command(self, text: str, user: User = ANN) -> list:
        """Sends a command and returns everything the bot did, not just the first message."""
        self.updates += 1
        self.session.sent.clear()
        update = Update(update_id=self.updates, message=self._message(user, text))
        await DISPATCHER.feed_update(self.bot, update)
        return list(self.session.sent)

    async def tap(self, data: str, user: User = ANN) -> list:
        self.updates += 1
        self.session.sent.clear()
        query = CallbackQuery(
            id="1", from_user=user, chat_instance="1", data=data, message=self._message(user, "-")
        )
        await DISPATCHER.feed_update(self.bot, Update(update_id=self.updates, callback_query=query))
        return list(self.session.sent)


def edited(sent: list) -> EditMessageText:
    return next(m for m in sent if isinstance(m, EditMessageText))


def buttons(method) -> dict[str, str]:
    return {b.text: b.callback_data for row in method.reply_markup.inline_keyboard for b in row}


def alerts(sent: list) -> list[str]:
    return [m.text for m in sent if isinstance(m, AnswerCallbackQuery) and m.show_alert]
