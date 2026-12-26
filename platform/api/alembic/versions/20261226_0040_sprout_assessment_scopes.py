"""Sprout may also know the Health Assessment and Simple Quiz (owner, 26 Dec 2026).

Data only. The topic policy is copied from the defaults once and then lives in
`companion_settings.policy`, so an installation made earlier does not have the
two new member-data scopes. Add them to the enabled list and to the
"assessments" topic, where that topic exists; nothing an administrator
changed is otherwise touched. Members still need version 2 of the Sprout
personalization words before either summary is used (companion/context.py).
"""

import json

import sqlalchemy as sa
from alembic import op

revision = "20261226_0040"
down_revision = "20261226_0039"
branch_labels = None
depends_on = None

NEW = ("health_assessment_summary", "simple_quiz_summary")


def _rows(bind):
    return bind.execute(sa.text("SELECT id, policy FROM companion_settings")).fetchall()


def _load(value):
    return json.loads(value) if isinstance(value, str) else (value or {})


def _save(bind, row_id, policy):
    value = "CAST(:policy AS JSONB)" if bind.dialect.name == "postgresql" else ":policy"
    bind.execute(sa.text(f"UPDATE companion_settings SET policy = {value} WHERE id = :id"),
                 {"policy": json.dumps(policy), "id": row_id})


def upgrade() -> None:
    bind = op.get_bind()
    for row_id, raw in _rows(bind):
        policy = _load(raw)
        enabled = list(policy.get("member_data_scopes_enabled") or [])
        policy["member_data_scopes_enabled"] = enabled + [s for s in NEW if s not in enabled]
        for topic in policy.get("topics") or []:
            if topic.get("key") == "assessments":
                scopes = list(topic.get("member_data_scopes") or [])
                topic["member_data_scopes"] = scopes + [s for s in NEW if s not in scopes]
        _save(bind, row_id, policy)


def downgrade() -> None:
    bind = op.get_bind()
    for row_id, raw in _rows(bind):
        policy = _load(raw)
        policy["member_data_scopes_enabled"] = [s for s in policy.get("member_data_scopes_enabled") or [] if s not in NEW]
        for topic in policy.get("topics") or []:
            topic["member_data_scopes"] = [s for s in topic.get("member_data_scopes") or [] if s not in NEW]
        _save(bind, row_id, policy)
