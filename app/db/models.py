from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    telegram_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    full_name: Mapped[str] = mapped_column(String(256))
    username: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Watch(Base):
    """One address watched on one chain for one user."""

    __tablename__ = "watches"
    __table_args__ = (UniqueConstraint("user_id", "chain_id", "address", name="watches_unique"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.telegram_id", ondelete="CASCADE"))
    chain_id: Mapped[int] = mapped_column(BigInteger)
    address: Mapped[str] = mapped_column(String(42))  # lowercase 0x...
    label: Mapped[str | None] = mapped_column(String(64))
    paused: Mapped[bool] = mapped_column(server_default=text("false"))
    # Transfers worth less than this many dollars are not reported (0 = report everything).
    min_usd: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default=text("0"))
    hide_unknown: Mapped[bool] = mapped_column(server_default=text("true"))
    # Events from blocks before this one are not reported (the head when the watch was added).
    start_block: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChainCursor(Base):
    """The last block of a chain that has been fully scanned."""

    __tablename__ = "chain_cursors"

    chain_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    last_block: Mapped[int] = mapped_column(BigInteger)


class Token(Base):
    """ERC-20 metadata read from the chain once and cached."""

    __tablename__ = "tokens"

    chain_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    address: Mapped[str] = mapped_column(String(42), primary_key=True)
    symbol: Mapped[str | None] = mapped_column(String(16))
    decimals: Mapped[int | None]


class Event(Base):
    """A transfer found on chain for one watch. Delivery to Telegram is tracked separately."""

    __tablename__ = "events"
    __table_args__ = (
        UniqueConstraint("watch_id", "tx_hash", "log_index", name="events_unique"),
        CheckConstraint("direction IN ('in', 'out', 'self')", name="events_direction"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    watch_id: Mapped[int] = mapped_column(ForeignKey("watches.id", ondelete="CASCADE"))
    chain_id: Mapped[int] = mapped_column(BigInteger)
    kind: Mapped[str] = mapped_column(String(16))  # native, erc20
    direction: Mapped[str] = mapped_column(String(8))
    token_address: Mapped[str | None] = mapped_column(String(42))  # null for the native coin
    counterparty: Mapped[str | None] = mapped_column(String(42))
    amount: Mapped[Decimal] = mapped_column(Numeric(78, 0))  # smallest units
    tx_hash: Mapped[str] = mapped_column(String(66))
    log_index: Mapped[int]  # -1 for native transfers
    block_number: Mapped[int] = mapped_column(BigInteger)
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Found, but held back by the wallet's filters. Kept so nothing silently disappears.
    suppressed: Mapped[bool] = mapped_column(server_default=text("false"))
