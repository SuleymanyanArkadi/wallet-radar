from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import User


async def upsert_user(
    session: AsyncSession, telegram_id: int, full_name: str, username: str | None
) -> None:
    """Creates the user or refreshes their name. Safe to call on every /start."""
    values = {"full_name": full_name, "username": username}
    statement = insert(User).values(telegram_id=telegram_id, **values)
    await session.execute(
        statement.on_conflict_do_update(index_elements=[User.telegram_id], set_=values)
    )
