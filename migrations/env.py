import asyncio

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import DatabaseSettings
from app.db.models import Base


def run(connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


async def main() -> None:
    engine = create_async_engine(DatabaseSettings().database_url)
    async with engine.connect() as connection:
        await connection.run_sync(run)
    await engine.dispose()


asyncio.run(main())
