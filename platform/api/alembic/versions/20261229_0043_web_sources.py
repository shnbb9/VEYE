"""The sites a web search returned for one of Sprout's replies.

Adds `companion_messages.web_sources`, empty for every reply there is. An older
revision of the API ignores it.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261229_0043"
down_revision = "20261229_0042"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("companion_messages", sa.Column("web_sources", sa.JSON().with_variant(postgresql.JSONB(), "postgresql"), nullable=False, server_default="[]"))


def downgrade() -> None:
    op.drop_column("companion_messages", "web_sources")
