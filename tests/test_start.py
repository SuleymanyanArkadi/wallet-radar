from chatter import ANN, DISPATCHER, Chatter
from sqlalchemy import select

from app.db.models import User


async def test_start_greets_and_remembers_the_user(sessions):
    DISPATCHER["sessions"] = sessions
    reply = await Chatter().say("/start")

    assert reply.text.startswith("Hi, Ann!")
    assert "never asks for a private key" in reply.text
    async with sessions() as session:
        users = (await session.scalars(select(User))).all()
    assert [u.telegram_id for u in users] == [ANN.id]


async def test_help_works_without_a_database():
    DISPATCHER["sessions"] = None
    reply = await Chatter().say("/help")

    assert "reads the blockchain" in reply.text
