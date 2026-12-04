from sqlalchemy import select

from app.db.models import User
from app.db.users import upsert_user


async def test_upsert_creates_then_updates_one_row(sessions):
    async with sessions.begin() as session:
        await upsert_user(session, 5_000_000_000, "Ann", "ann")
        await upsert_user(session, 5_000_000_000, "Ann Lee", None)

    async with sessions() as session:
        users = (await session.scalars(select(User))).all()

    assert [(u.telegram_id, u.full_name, u.username) for u in users] == [
        (5_000_000_000, "Ann Lee", None)
    ]
