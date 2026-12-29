"""The day of meals that Sprout and a member are putting together.

Adds `companion_conversations.plan`, empty for every conversation there is. It
goes when the day is saved to Meal Planning, stopped, or left for a day, and
with the conversation. An older revision of the API ignores it.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261229_0044"
down_revision = "20261229_0043"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("companion_conversations", sa.Column("plan", sa.JSON(none_as_null=True).with_variant(postgresql.JSONB(none_as_null=True), "postgresql"), nullable=True))


def downgrade() -> None:
    op.drop_column("companion_conversations", "plan")
