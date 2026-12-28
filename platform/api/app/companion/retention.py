"""How long Sprout conversations are kept (owner, 24 Dec 2026).

Until the account is deleted (the default, and how it always was), or a number
of days since the conversation was last used. The console chooses; the nightly
housekeeping removes what is older. Nobody deletes a conversation on demand.

What is never removed here, whatever the setting: a conversation that was
handed to a person or answered as somebody who may not be safe. Those are
recognised by what is recorded about them, not by their words:

  * `flagged` on the conversation (set whenever it is handed over, and never
    unset by reading or resolving it), and
  * a policy decision for the conversation that was an escalation, a safety
    answer (`support`), or matched one of the distress rules (`safety:`).

Their messages and those decision rows stay as they are. Whole conversations go
or stay, never single messages, so a conversation that is shown a page at a
time never has a gap. A member's erasure still removes everything of theirs.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import exists, or_
from sqlalchemy.orm import Session

from app.companion.models import CompanionConversation, CompanionFeedback, CompanionMessage, CompanionMessageSource, CompanionPolicyDecision
from app.companion.policy import OUTCOME_ESCALATE, OUTCOME_SUPPORT
from app.product_settings.models import ProductSetting

RETENTION_KEY = "companion_conversation_retention"
UNTIL_ACCOUNT_DELETED = "until_account_deleted"
CHOICES: dict[str | int, str] = {UNTIL_ACCOUNT_DELETED: "Until the account is deleted", 30: "1 month", 90: "3 months",
                                 180: "6 months", 365: "1 year"}
DEFAULT = UNTIL_ACCOUNT_DELETED
SAFETY_RULE = "safety:"     # app.companion.service.SAFETY_RULE, without importing the service
BATCH = 200


def valid(value) -> bool:
    # bool is an int in Python; True must not pass as one day.
    return not isinstance(value, bool) and value in CHOICES


def read_retention(db: Session) -> tuple[str | int, datetime | None, str | None]:
    row = db.get(ProductSetting, RETENTION_KEY)
    if row is None:
        return DEFAULT, None, None
    value = (row.value or {}).get("value")
    return (value if value is not None and valid(value) else DEFAULT), row.updated_at, row.updated_by


def write_retention(db: Session, value: str | int, *, by: str) -> None:
    if not valid(value):
        raise ValueError("Keep conversations until the account is deleted, or for 30, 90, 180 or 365 days.")
    row = db.get(ProductSetting, RETENTION_KEY)
    if row is None:
        db.add(ProductSetting(key=RETENTION_KEY, value={"value": value}, updated_by=by))
    else:
        row.value = {"value": value}
        row.updated_by = by
    db.flush()


def _handed_over():
    """Conversations that must stay: as a SQL condition on CompanionConversation."""
    decided = exists().where(
        CompanionPolicyDecision.conversation_id == CompanionConversation.id,
        or_(CompanionPolicyDecision.outcome.in_((OUTCOME_ESCALATE, OUTCOME_SUPPORT)),
            CompanionPolicyDecision.matched_rule.like(f"{SAFETY_RULE}%")))
    return or_(CompanionConversation.flagged.is_(True), decided)


def prune_conversations(db: Session, *, dry_run: bool = False, now: datetime | None = None, batch: int = BATCH) -> dict:
    """Conversations last used before the window, with everything recorded
    about them, a batch per transaction. Returns what was (or would be) removed."""
    keep, _, _ = read_retention(db)
    if keep == UNTIL_ACCOUNT_DELETED:
        return {"conversations": 0, "messages": 0}
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=int(keep))
    due = (db.query(CompanionConversation.id)
           .filter(CompanionConversation.last_message_at < cutoff, ~_handed_over())
           .order_by(CompanionConversation.last_message_at, CompanionConversation.id))
    if dry_run:
        ids = [cid for (cid,) in due]
        messages = db.query(CompanionMessage.id).filter(CompanionMessage.conversation_id.in_(ids)).count() if ids else 0
        return {"would_remove_conversations": len(ids), "would_remove_messages": messages}
    removed = {"conversations": 0, "messages": 0}
    while True:
        # Skipping a conversation somebody is writing to this moment: it is
        # not idle, and the next run looks again.
        ids = [cid for (cid,) in due.limit(batch).with_for_update(skip_locked=True)]
        if not ids:
            return removed
        spoken = [mid for (mid,) in db.query(CompanionMessage.id).filter(CompanionMessage.conversation_id.in_(ids))]
        if spoken:
            db.query(CompanionMessageSource).filter(CompanionMessageSource.message_id.in_(spoken)).delete(synchronize_session=False)
            db.query(CompanionFeedback).filter(CompanionFeedback.message_id.in_(spoken)).delete(synchronize_session=False)
            db.query(CompanionMessage).filter(CompanionMessage.id.in_(spoken)).delete(synchronize_session=False)
        # Keyed by conversation without a foreign key, as erasure names them.
        # None of these is a hand-over: a conversation with one is never due.
        db.query(CompanionPolicyDecision).filter(CompanionPolicyDecision.conversation_id.in_(ids)).delete(synchronize_session=False)
        db.query(CompanionFeedback).filter(CompanionFeedback.conversation_id.in_(ids)).delete(synchronize_session=False)
        db.query(CompanionConversation).filter(CompanionConversation.id.in_(ids)).delete(synchronize_session=False)
        db.commit()     # one batch, one short transaction
        removed["conversations"] += len(ids)
        removed["messages"] += len(spoken)
