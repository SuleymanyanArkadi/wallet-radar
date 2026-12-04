"""dust filters"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "watches",
        sa.Column("min_usd", sa.Numeric(18, 2), server_default=sa.text("0"), nullable=False),
    )
    op.add_column(
        "watches",
        sa.Column("hide_unknown", sa.Boolean(), server_default=sa.text("true"), nullable=False),
    )
    op.add_column(
        "events",
        sa.Column("suppressed", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("events", "suppressed")
    op.drop_column("watches", "hide_unknown")
    op.drop_column("watches", "min_usd")
