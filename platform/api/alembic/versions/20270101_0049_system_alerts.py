"""Alerts: what is wrong in Veye itself, counted on one row until it is settled."""

import sqlalchemy as sa

from alembic import op

revision = "20270101_0049"
down_revision = "20270101_0048"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "system_alerts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("place", sa.String(160), nullable=False),
        sa.Column("detail", sa.String(80), nullable=False),
        sa.Column("times", sa.Integer(), nullable=False),
        sa.Column("first_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("told_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("settled_by", sa.String(160), nullable=True),
    )
    op.create_index("uq_system_alerts_open", "system_alerts", ["kind", "place", "detail"], unique=True,
                    postgresql_where=sa.text("settled_at IS NULL"), sqlite_where=sa.text("settled_at IS NULL"))
    op.create_index("ix_system_alerts_last_at", "system_alerts", ["last_at"])


def downgrade() -> None:
    op.drop_table("system_alerts")
