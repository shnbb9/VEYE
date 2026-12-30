"""When a member last opened the bell, and an unproven address signed up twice.

Adds `members.bell_seen_at` and `user_accounts.password_contested`. An older
revision of the API ignores both.
"""

import sqlalchemy as sa
from alembic import op

revision = "20261230_0045"
down_revision = "20261229_0044"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("members", sa.Column("bell_seen_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("user_accounts", sa.Column("password_contested", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("user_accounts", "password_contested")
    op.drop_column("members", "bell_seen_at")
