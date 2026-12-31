"""Sprout no longer offers to pass a message to a coach.

The first words of `companion_settings.fallback` said "your coach can pick it
up. Would you like me to pass it on?", and nothing passes anything on. New
installations have had other words since 26 Dec 2026; a database made before
that kept the old ones. Only a row that still holds exactly the old words is
changed: what an administrator wrote stays. Going back changes nothing.
"""

import sqlalchemy as sa
from alembic import op

revision = "20261231_0047"
down_revision = "20261230_0046"
branch_labels = None
depends_on = None

OLD = "That is outside what I can help with, but your coach can pick it up. Would you like me to pass it on?"
NEW = "That one is outside what I can help with, but I'm happy to help with your meals, food choices or your progress in Veye."


def upgrade() -> None:
    op.get_bind().execute(sa.text("UPDATE companion_settings SET fallback = :new WHERE fallback = :old"), {"new": NEW, "old": OLD})


def downgrade() -> None:
    pass
