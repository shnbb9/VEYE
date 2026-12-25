"""What Sprout offers beside an answer, and which traces are synthetic.

Additive. `suggested_actions`: the buttons shown under a reply, so that they
are still there when the conversation is opened again. `options`: the switches
on the Companion Settings page; a key that is absent is on, so a row written
before this behaves as it did. `is_synthetic`: whether a trace came from a demo
or test account; null on the rows from before, where nobody recorded it.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261225_0037"
down_revision = "20261222_0036"
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column("companion_messages", sa.Column("suggested_actions", JSON, nullable=False, server_default="[]"))
    op.add_column("companion_settings", sa.Column("options", JSON, nullable=False, server_default="{}"))
    op.add_column("ai_trace_events", sa.Column("is_synthetic", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("ai_trace_events", "is_synthetic")
    op.drop_column("companion_settings", "options")
    op.drop_column("companion_messages", "suggested_actions")
