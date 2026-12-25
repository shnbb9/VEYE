"""Appearance: Light, Dark or Match device, chosen per account.

Additive. One column on the account, so the choice follows the person to any
device and a dual-access person sees the same in the member app and the
console. Every account, new and existing, starts on "device" (owner,
25 Dec 2026): the server default fills the rows already there.
"""

import sqlalchemy as sa
from alembic import op

revision = "20261226_0039"
down_revision = "20261225_0038"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("user_accounts", sa.Column("appearance", sa.String(length=8), nullable=False, server_default="device"))


def downgrade() -> None:
    op.drop_column("user_accounts", "appearance")
