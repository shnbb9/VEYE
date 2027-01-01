"""The old meal builder's table goes

The builder was removed on 28 Dec 2026 and nothing reads `member_how_to_plans`
since 1 Jan 2027. Should a row still be there, this stops and deletes nothing:
it would be something a member wrote, and a person decides about it.

Revision ID: 20270101_0048
Revises: 20261231_0047
"""

import sqlalchemy as sa

from alembic import op

revision = "20270101_0048"
down_revision = "20261231_0047"
branch_labels = None
depends_on = None


def upgrade() -> None:
    kept = op.get_bind().execute(sa.text("SELECT count(*) FROM member_how_to_plans")).scalar()
    if kept:
        raise RuntimeError(f"member_how_to_plans still holds {kept} row(s). Nothing was deleted; decide about them first.")
    op.drop_table("member_how_to_plans")


def downgrade() -> None:
    op.create_table(
        "member_how_to_plans",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("member_id", sa.Uuid(), sa.ForeignKey("members.id", ondelete="CASCADE"), nullable=False),
        sa.Column("state", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_member_how_to_plans_member_id", "member_how_to_plans", ["member_id"])
