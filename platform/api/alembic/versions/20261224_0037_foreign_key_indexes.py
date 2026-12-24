"""Indexes on four foreign keys that a delete follows.

PostgreSQL does not index the referring side of a foreign key. ON DELETE
CASCADE / SET NULL then finds the referring rows by reading the whole table:

  * companion_messages.policy_decision_id (SET NULL): every policy decision an
    erasure removes scanned every Sprout message of every member;
  * member_health_permission_events.permission_id and
    member_sprout_permission_events.permission_id (CASCADE);
  * member_invitations.member_id (SET NULL).

Built CONCURRENTLY on PostgreSQL, outside the migration's transaction, so the
revision still serving keeps writing to these tables while they are built.
If a concurrent build fails it leaves an INVALID index that IF NOT EXISTS
would then skip: drop it (DROP INDEX CONCURRENTLY <name>) and run again.
"""

from alembic import op


revision = "20261224_0037"
down_revision = "20261222_0036"
branch_labels = None
depends_on = None

# The names `index=True` gives these columns in the models.
INDEXES = (
    ("ix_companion_messages_policy_decision_id", "companion_messages", ["policy_decision_id"]),
    ("ix_member_health_permission_events_permission_id", "member_health_permission_events", ["permission_id"]),
    ("ix_member_sprout_permission_events_permission_id", "member_sprout_permission_events", ["permission_id"]),
    ("ix_member_invitations_member_id", "member_invitations", ["member_id"]),
)


def _postgresql() -> bool:
    return op.get_context().dialect.name == "postgresql"


def upgrade() -> None:
    if _postgresql():
        with op.get_context().autocommit_block():
            for name, table, columns in INDEXES:
                op.create_index(name, table, columns, if_not_exists=True, postgresql_concurrently=True)
        return
    for name, table, columns in INDEXES:
        op.create_index(name, table, columns, if_not_exists=True)


def downgrade() -> None:
    if _postgresql():
        with op.get_context().autocommit_block():
            for name, table, _ in reversed(INDEXES):
                op.drop_index(name, table_name=table, if_exists=True, postgresql_concurrently=True)
        return
    for name, table, _ in reversed(INDEXES):
        op.drop_index(name, table_name=table, if_exists=True)
