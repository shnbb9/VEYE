"""Daily Health tips written by a model, and what the team did with them.

Additive: a new table. The switch itself is a row in product_settings
(key daily_tip_mode); absent means "the team writes it", as before.
"""

import sqlalchemy as sa
from alembic import op

revision = "20261222_0036"
down_revision = "20261221_0035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "daily_tips",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("written_for", sa.Date(), nullable=False),
        sa.Column("origin", sa.String(16), nullable=False),
        sa.Column("claim", sa.String(40), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("body", sa.Text(), nullable=False, server_default=""),
        sa.Column("provider", sa.String(40), nullable=True),
        sa.Column("model", sa.String(80), nullable=True),
        sa.Column("prompt_version", sa.String(40), nullable=False),
        sa.Column("note", sa.String(300), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("requested_by", sa.String(160), nullable=True),
        sa.Column("decided_by", sa.String(160), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("written_for", "origin", "claim", name="uq_daily_tips_day_claim"),
    )
    op.create_index("ix_daily_tips_created_at", "daily_tips", ["created_at"])
    op.create_index("ix_daily_tips_status", "daily_tips", ["status"])


def downgrade() -> None:
    op.drop_index("ix_daily_tips_status", table_name="daily_tips")
    op.drop_index("ix_daily_tips_created_at", table_name="daily_tips")
    op.drop_table("daily_tips")
