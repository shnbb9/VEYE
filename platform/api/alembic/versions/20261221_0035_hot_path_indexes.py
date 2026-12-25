"""Indexes for the queries the production pre-mortem found reading whole tables.

Each one serves a query that runs on a hot path or grows without bound:

  * health_number_attempts (member_id, completed_at, created_at): each
    member's newest attempts, for the Members list, Home, Member 360 and trends.
  * companion_messages (conversation_id, created_at): a conversation's
    messages in order, on every Sprout turn and every app open.
  * companion_policy_decisions (created_at) and (member_id, created_at): the
    safety analytics window, and the member's recent decisions on every turn.
  * ai_trace_events (created_at): the AI monitoring window.
  * admin_audit_log (entity_type, entity_id, created_at) and (created_at, id):
    a member's account activity, and the audit page's newest-first order.
  * food_diary_entries (member_id, entry_date, created_at): a member's diary
    on every add, edit and delete.
  * idempotency_records (subject) and (created_at): erasure by subject, and
    the housekeeping prune.
  * rate_limit_events (created_at) and auth_sign_in_attempts (created_at):
    the housekeeping prunes.
  * notification_outbox (status, created_at): the scheduled delivery's
    "what is due" query.

Additive only, so the revision still serving is unaffected. The tables are
small before launch; on a populated database, create these by hand with
CREATE INDEX CONCURRENTLY before running this revision (it then skips them).
"""

from alembic import op


revision = "20261221_0035"
down_revision = "20261125_0034"
branch_labels = None
depends_on = None

INDEXES = (
    ("ix_health_number_attempts_member_completed", "health_number_attempts", ["member_id", "completed_at", "created_at"]),
    ("ix_companion_messages_conversation_created", "companion_messages", ["conversation_id", "created_at"]),
    ("ix_companion_policy_decisions_created_at", "companion_policy_decisions", ["created_at"]),
    ("ix_companion_policy_decisions_member_created", "companion_policy_decisions", ["member_id", "created_at"]),
    ("ix_ai_trace_events_created_at", "ai_trace_events", ["created_at"]),
    ("ix_admin_audit_log_entity", "admin_audit_log", ["entity_type", "entity_id", "created_at"]),
    ("ix_admin_audit_log_created", "admin_audit_log", ["created_at", "id"]),
    ("ix_food_diary_entries_member_date", "food_diary_entries", ["member_id", "entry_date", "created_at"]),
    ("ix_idempotency_records_subject", "idempotency_records", ["subject"]),
    ("ix_idempotency_records_created_at", "idempotency_records", ["created_at"]),
    ("ix_rate_limit_events_created_at", "rate_limit_events", ["created_at"]),
    ("ix_auth_sign_in_attempts_created_at", "auth_sign_in_attempts", ["created_at"]),
    ("ix_notification_outbox_status_created", "notification_outbox", ["status", "created_at"]),
)


def upgrade() -> None:
    for name, table, columns in INDEXES:
        op.create_index(name, table, columns, if_not_exists=True)


def downgrade() -> None:
    for name, table, _ in reversed(INDEXES):
        op.drop_index(name, table_name=table, if_exists=True)
