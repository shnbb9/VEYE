"""The AI usage meter: daily totals, and one member's own limit.

Additive: two new tables and nothing else. `ai_usage_days` holds how much and
nothing of what was said. Unique in two halves because no NULL equals another:
a member's rows, and those that are no one member's.
"""

import sqlalchemy as sa
from alembic import op

revision = "20261228_0041"
down_revision = "20261226_0040"
branch_labels = None
depends_on = None

NOT_A_MEMBERS = sa.text("member_id IS NULL")
A_MEMBERS = sa.text("member_id IS NOT NULL")


def upgrade() -> None:
    op.create_table(
        "ai_usage_days",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("purpose", sa.String(24), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("model", sa.String(120), nullable=False),
        sa.Column("member_id", sa.Uuid(), sa.ForeignKey("members.id", ondelete="CASCADE"), nullable=True),
        sa.Column("calls", sa.Integer(), nullable=False),
        sa.Column("failed_calls", sa.Integer(), nullable=False),
        sa.Column("input_tokens", sa.BigInteger(), nullable=False),
        sa.Column("output_tokens", sa.BigInteger(), nullable=False),
        sa.Column("unreported_calls", sa.Integer(), nullable=False),
        sa.Column("estimated_cost_usd", sa.Float(), nullable=False),
        sa.Column("unpriced_calls", sa.Integer(), nullable=False),
    )
    op.create_index("uq_ai_usage_days_member", "ai_usage_days", ["day", "purpose", "provider", "model", "member_id"],
                    unique=True, postgresql_where=A_MEMBERS, sqlite_where=A_MEMBERS)
    op.create_index("uq_ai_usage_days_nobody", "ai_usage_days", ["day", "purpose", "provider", "model"],
                    unique=True, postgresql_where=NOT_A_MEMBERS, sqlite_where=NOT_A_MEMBERS)
    op.create_index("ix_ai_usage_days_member_day", "ai_usage_days", ["member_id", "day"])
    op.create_table(
        "ai_member_limits",
        sa.Column("member_id", sa.Uuid(), sa.ForeignKey("members.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("messages_a_day", sa.Integer(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(160), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("ai_member_limits")
    op.drop_index("ix_ai_usage_days_member_day", table_name="ai_usage_days")
    op.drop_index("uq_ai_usage_days_nobody", table_name="ai_usage_days")
    op.drop_index("uq_ai_usage_days_member", table_name="ai_usage_days")
    op.drop_table("ai_usage_days")
