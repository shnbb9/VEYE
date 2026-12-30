"""What the Veye team said about the foods that members add.

Adds `custom_food_reviews`: one row for each food and list, with the answer, the
line for the member, and the group it joined when it was put on the list for
everyone. Members' own rows are not touched. An older revision ignores it.
"""

import sqlalchemy as sa
from alembic import op

revision = "20261230_0046"
down_revision = "20261230_0045"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "custom_food_reviews",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("name_key", sa.String(120), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("decision", sa.String(16), nullable=False),
        sa.Column("note", sa.String(200), nullable=False, server_default=""),
        sa.Column("decided_by", sa.String(160), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("group_label", sa.String(120), nullable=True),
        sa.Column("last_label", sa.String(16), nullable=True),
        sa.Column("listed_by", sa.String(160), nullable=True),
        sa.Column("listed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("category", "name_key", name="uq_custom_food_reviews_food"),
    )


def downgrade() -> None:
    op.drop_table("custom_food_reviews")
