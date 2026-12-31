"""MemberContextService: the only Companion-facing route to member data.

It returns short structured summaries for the scopes the policy decision
allows, and what they wrote and chose themselves where they agreed to that
(records.py) — never a direct identifier from their account. The models use
`extra="forbid"`, so a field that is not declared cannot exist in the context
at all (the structural allowlist)."""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy.orm import Session

from app.assessments.repository import health_number_history
from app.auth.principal import CurrentPrincipal
from app.companion import records
from app.companion.personalization import MEMBER_FIRST_NAME_TOKEN
from app.companion.policy import MEMBER_DATA_SCOPES, PolicyDecision
from app.companion.providers.llm import DataClassification, LLMProvider, classify_for, leaves_veye
from app.companion.records import FoodChoices, FoodDiaryEntries, MealPhotos, MealPlans, MoodEntries, ResultHistory, Summary as _Summary, meal_bucket
from app.progress.blood_markers.repository import blood_markers_history
from app.progress.body_composition.repository import body_composition_history
from app.progress.health_assessment.repository import health_assessment_history
from app.progress.simple_quiz.repository import simple_quiz_history
from app.sprout_permission.service import SproutPermissionService
from app.sprout_permission.terms import covers
from app.storage.object_storage import ObjectStorage


ResultTrend = Literal["improved", "higher", "unchanged", "first"]
MoodTrend = Literal["steadier", "lower", "unchanged", "too_few"]
HowOften = Literal["most_days", "some_days", "occasional", "none"]


class HealthNumberSummary(_Summary):
    displayed_score: float
    status: str
    category: str
    completed_month: str
    attempts: int
    trend: ResultTrend


class BodyCompositionSummary(_Summary):
    bmi: float | None
    body_fat_percent: int | None
    body_fat_available: bool
    completed_month: str
    attempts: int


class BloodMarkerSummary(_Summary):
    in_range: dict[str, bool | None]
    classification: dict[str, str | None]
    recommendation_state: str
    completed_month: str
    attempts: int


class MoodSummary(_Summary):
    """How the member has been feeling, as counts and a trend: arithmetic, and
    none of their words. The days and notes themselves are `records.MoodEntries`,
    which the first two versions of the permission words did not cover."""

    days_logged_30d: int
    distribution_30d: dict[str, int]
    most_common: str | None
    balance_score: int | None          # 0-100, the client's formula
    balance_entries: int
    balance_window_days: int
    trend: MoodTrend
    day_streak: int
    latest_month: str | None


class FoodPatternSummary(_Summary):
    """How consistently the member logs and plans: how many days, how
    regularly, which meals tend to be recorded, and whether a plan is in play.
    What they ate is `records.FoodDiaryEntries`."""

    entries_30d: int
    days_logged_30d: int
    days_saved_30d: int
    entries_per_logged_day: float | None
    common_meal_times: list[str]
    logging: HowOften
    meal_plans_saved: int
    plan_assigned_within_7d: bool


class HealthAssessmentSummary(_Summary):
    """The Health Status Report: a total of 11-33, lower is better. No answers,
    and no supplement amount: Sprout never gives an amount."""

    total: int
    status: str
    completed_month: str
    attempts: int
    trend: ResultTrend


class SimpleQuizSummary(_Summary):
    """The Simple Quiz is a count and nothing more: no bands, no judgement."""

    yes_count: int
    no_count: int
    previous_yes_count: int | None
    completed_month: str
    attempts: int


class UnavailableSummary(_Summary):
    available: Literal[False] = False
    reason: str


class MemberContext(_Summary):
    """Everything the prompt may know about the member. Note what is absent:
    no name, email, phone, birth date, address, account or member id.

    `scopes` are the ones whose records were opened, so it is empty when the
    member's Sprout choice is off, whatever the topic would have allowed."""

    scopes: tuple[str, ...]
    personalization_token: str = MEMBER_FIRST_NAME_TOKEN
    health_number: HealthNumberSummary | UnavailableSummary | None = None
    body_composition: BodyCompositionSummary | UnavailableSummary | None = None
    blood_markers: BloodMarkerSummary | UnavailableSummary | None = None
    mood: MoodSummary | UnavailableSummary | None = None
    food_pattern: FoodPatternSummary | UnavailableSummary | None = None
    health_assessment: HealthAssessmentSummary | UnavailableSummary | None = None
    simple_quiz: SimpleQuizSummary | UnavailableSummary | None = None
    result_history: ResultHistory | UnavailableSummary | None = None
    food_diary: FoodDiaryEntries | UnavailableSummary | None = None
    mood_entries: MoodEntries | UnavailableSummary | None = None
    food_choices: FoodChoices | UnavailableSummary | None = None
    meal_plans: MealPlans | UnavailableSummary | None = None
    meal_photos: MealPhotos | UnavailableSummary | None = None

    def lines(self) -> list[str]:
        """Prompt rendering: a line per scope, and one between those that are
        missing for the same reason. No identifiers."""
        out: list[str] = []
        missing: dict[str, list[str]] = {}
        for field in FIELDS.values():
            summary = getattr(self, field)
            if isinstance(summary, UnavailableSummary):
                missing.setdefault(summary.reason, []).append(field)
            elif isinstance(summary, (ResultHistory, FoodDiaryEntries, MoodEntries, FoodChoices, MealPlans, MealPhotos)):
                out += summary.lines()
        return [*self._figures(), *out, *(f"- {', '.join(names)}: not available ({reason})" for reason, names in missing.items())]

    def _figures(self) -> list[str]:
        out: list[str] = []
        if self.health_number is not None:
            hn = self.health_number
            if isinstance(hn, HealthNumberSummary):
                trend = {"improved": "improved since the previous result", "higher": "higher than the previous result",
                         "unchanged": "unchanged from the previous result", "first": "first result"}[hn.trend]
                out.append(f"- health_number: {hn.displayed_score:.1f} ({hn.status}; {hn.category} pattern; {trend}; "
                           f"{hn.attempts} result(s); latest {hn.completed_month}). Lower is better on the 1-10 scale.")
        if self.body_composition is not None:
            bc = self.body_composition
            if isinstance(bc, BodyCompositionSummary):
                fat = f"body fat {bc.body_fat_percent}%" if bc.body_fat_available else "body fat not available for those measurements"
                bmi = f"BMI {bc.bmi}" if bc.bmi is not None else "BMI not available"
                out.append(f"- body_composition: {bmi}; {fat}; {bc.attempts} result(s); latest {bc.completed_month}.")
        if self.blood_markers is not None:
            bm = self.blood_markers
            if isinstance(bm, BloodMarkerSummary):
                flags = ", ".join(f"{k} {'in range' if v else 'out of range' if v is False else 'not entered'}" for k, v in bm.in_range.items())
                out.append(f"- blood_markers: {flags}; suggestion state {bm.recommendation_state}; {bm.attempts} result(s); latest {bm.completed_month}.")
        if self.mood is not None:
            md = self.mood
            if isinstance(md, MoodSummary):
                spread = ", ".join(f"{mood} x{count}" for mood, count in md.distribution_30d.items())
                trend = {"steadier": "steadier than the previous 30 days", "lower": "lower than the previous 30 days",
                         "unchanged": "about the same as the previous 30 days",
                         "too_few": "too few entries to compare with the previous 30 days"}[md.trend]
                balance = f"balance {md.balance_score}/100 over {md.balance_entries} day(s)" if md.balance_score is not None else "balance not available"
                out.append(f"- mood: {md.days_logged_30d} day(s) logged in the last 30 ({spread}); most often {md.most_common}; "
                           f"{balance}; {trend}; current streak {md.day_streak} day(s). "
                           "These are the member's own entries, not a diagnosis.")
        if self.food_pattern is not None:
            fp = self.food_pattern
            if isinstance(fp, FoodPatternSummary):
                habit = {"most_days": "logs on most days", "some_days": "logs on some days",
                         "occasional": "logs occasionally", "none": "has not logged recently"}[fp.logging]
                times = ", ".join(fp.common_meal_times) if fp.common_meal_times else "no pattern yet"
                plan = "a meal plan is assigned to a day this week" if fp.plan_assigned_within_7d else "no meal plan assigned this week"
                out.append(f"- food_pattern: {habit} ({fp.days_logged_30d} day(s), {fp.entries_30d} entries in the last 30, "
                           f"{fp.days_saved_30d} day(s) marked complete); usually records {times}; "
                           f"{fp.meal_plans_saved} saved meal plan(s); {plan}.")
        if self.health_assessment is not None:
            ha = self.health_assessment
            if isinstance(ha, HealthAssessmentSummary):
                trend = {"improved": "lower (better) than the previous result", "higher": "higher than the previous result",
                         "unchanged": "unchanged from the previous result", "first": "first result"}[ha.trend]
                out.append(f"- health_assessment: total {ha.total} of 33 ({ha.status}; {trend}; {ha.attempts} result(s); "
                           f"latest {ha.completed_month}). Lower is better on the 11-33 scale.")
        if self.simple_quiz is not None:
            sq = self.simple_quiz
            if isinstance(sq, SimpleQuizSummary):
                before = f"; previously {sq.previous_yes_count} yes" if sq.previous_yes_count is not None else ""
                out.append(f"- simple_quiz: {sq.yes_count} yes and {sq.no_count} no of 8{before}; taken {sq.attempts} time(s); "
                           f"latest {sq.completed_month}. It is a count only, with no score or range.")
        return out


class ApplicationState(_Summary):
    """Where the member is in the application, which is not how they are.

    `saved` says only whether something exists, never what it holds. It is
    still theirs, so it is None unless they let Sprout use it. Whether they
    have Food Choices was not in the first two versions of the words: here it
    decides which button Veye shows and is not told to the model."""

    returning: bool = False
    intro_guide: Literal["not_started", "in_progress", "paused", "completed", "skipped"] | None = None
    saved: dict[str, bool] | None = None

    def lines(self, *, next_step: str | None = None) -> list[str]:
        out = [f"- conversation: {'they have talked to you before' if self.returning else 'this is their first conversation with you'}"]
        if self.intro_guide is not None:
            out.append(f"- introduction guide: {self.intro_guide.replace('_', ' ')}")
        if self.saved is not None:
            names = {"has_health_number": "a Health Number", "has_meal_plan": "a meal plan", "has_diary_entry": "a Food Diary entry"}
            have = [name for key, name in names.items() if self.saved.get(key)]
            out.append(f"- saved so far: {', '.join(have) if have else 'nothing yet'}")
            if next_step:
                out.append(f"- a natural next step, if they ask what to do: {next_step}")
        return out


# Where each summary goes.
FIELDS = {"health_number_summary": "health_number", "body_composition_summary": "body_composition", "blood_marker_summary": "blood_markers",
           "mood_summary": "mood", "food_pattern_summary": "food_pattern", "health_assessment_summary": "health_assessment",
           "simple_quiz_summary": "simple_quiz", "result_history": "result_history", "food_diary_entries": "food_diary",
           "mood_entries": "mood_entries", "food_choices": "food_choices", "meal_plans": "meal_plans", "meal_photos": "meal_photos"}


def _month(value: datetime) -> str:
    return value.strftime("%Y-%m")


class MemberContextService:
    def __init__(self, db: Session, *, llm: LLMProvider | None = None, media: ObjectStorage | None = None) -> None:
        """`llm`: who the prompt this context goes into is for. `media`: where
        the meal photos are, for a prompt that may carry them."""
        self.db = db
        self.media = media
        self.outside = llm is not None and leaves_veye(llm)
        # And it is the one service that the permission words name.
        self.covered = llm is not None and covers(llm.describe())

    def may_use(self, principal: CurrentPrincipal, *, hold: bool = False) -> bool:
        """The member's own Sprout choice, read now and never cached. Sharing
        with the Veye team is a different choice and is not looked at here.

        A real member's information leaves Veye only for the service that the
        permission words name, and only for somebody who agreed to words that
        name it (sprout_permission/terms.py), whatever the provider has been
        configured or cleared for."""
        if principal.member_id is None:
            return False
        outside = self.outside and classify_for(principal) is DataClassification.REAL_MEMBER
        if outside and not self.covered:
            return False
        return SproutPermissionService(self.db).personalizes(principal.member_id, hold=hold, outside=outside)

    def application_state(self, principal: CurrentPrincipal, *, returning: bool, with_saved: bool) -> ApplicationState:
        """`with_saved`: the question is one that it helps with. What a member
        has done in Veye goes to an outside AI company on the same terms as
        their health information, and not otherwise."""
        from app.guided_flows.models import MemberGuidedFlowSession

        if principal.member_id is None:
            return ApplicationState(returning=returning)
        outside = self.outside and classify_for(principal) is DataClassification.REAL_MEMBER
        may = self.may_use(principal) if with_saved or outside else False
        guide = None
        if may or not outside:
            session = (self.db.query(MemberGuidedFlowSession.status)
                       .filter(MemberGuidedFlowSession.member_id == principal.member_id, MemberGuidedFlowSession.flow_key == "first_time_user")
                       .order_by(MemberGuidedFlowSession.started_at.desc()).first())
            guide = session.status if session is not None else "not_started"
        return ApplicationState(returning=returning, intro_guide=guide,  # type: ignore[arg-type]  # one of its words: checked when saved, and again here
                                saved=self._saved(principal.member_id) if may and with_saved else None)

    def _saved(self, member_id: UUID) -> dict[str, bool]:
        from app.food.models import FoodDiaryEntry
        from app.food_choices.models import has_food_choices

        return {
            "has_health_number": bool(health_number_history(self.db, member_id)),
            "has_food_choices": has_food_choices(self.db, member_id),
            "has_meal_plan": _meal_plan_counts(self.db, member_id, date.today())[0] > 0,
            "has_diary_entry": self.db.query(FoodDiaryEntry.id).filter(FoodDiaryEntry.member_id == member_id).first() is not None,
        }

    def build(self, principal: CurrentPrincipal, requested_scopes: list[str] | tuple[str, ...], decision: PolicyDecision, *, asking: str = "",
              photos_of: date | None = None) -> MemberContext:
        if not principal.is_member or principal.member_id is None:
            return MemberContext(scopes=())
        allowed = [s for s in requested_scopes if s in decision.member_data_scopes and s in MEMBER_DATA_SCOPES]
        context: dict = {"scopes": tuple(allowed)}
        member_id = principal.member_id

        if not self.may_use(principal):
            context["scopes"] = ()
            withheld = UnavailableSummary(
                reason="the member has not turned on Sprout personalization, so Sprout answers without their health information; "
                       "they can turn it on in Settings, under Your privacy choices")
            for scope, field in FIELDS.items():
                if scope in allowed:
                    context[field] = withheld
            return MemberContext(**context)
        # What the words they agreed to did not name is not used, however the
        # words read now (sprout_permission/terms.py, agreed_scopes).
        agreed = SproutPermissionService(self.db).agreed_to(member_id)
        if any(scope not in agreed for scope in allowed):
            not_agreed = UnavailableSummary(reason="not covered by the words this member agreed to; they can turn personalization on again in Settings to include it")
            for scope in allowed:
                if scope not in agreed:
                    context[FIELDS[scope]] = not_agreed
            allowed = [scope for scope in allowed if scope in agreed]
            context["scopes"] = tuple(allowed)
        if "health_number_summary" in allowed:
            history = health_number_history(self.db, member_id)
            if history:
                latest = history[0]
                previous = history[1] if len(history) > 1 else None
                trend: ResultTrend
                if previous is None:
                    trend = "first"
                elif float(latest.displayed_score) < float(previous.displayed_score):
                    trend = "improved"
                elif float(latest.displayed_score) > float(previous.displayed_score):
                    trend = "higher"
                else:
                    trend = "unchanged"
                context["health_number"] = HealthNumberSummary(
                    displayed_score=float(latest.displayed_score), status=latest.status, category=latest.category,
                    completed_month=_month(latest.completed_at), attempts=len(history), trend=trend,
                )
            else:
                context["health_number"] = UnavailableSummary(reason="no Health Number saved yet")
        if "body_composition_summary" in allowed:
            bodies = body_composition_history(self.db, member_id)
            if bodies:
                body = bodies[0]
                context["body_composition"] = BodyCompositionSummary(
                    bmi=float(body.bmi) if body.bmi is not None else None, body_fat_percent=body.body_fat_percent,
                    body_fat_available=body.body_fat_percent is not None, completed_month=_month(body.completed_at),
                    attempts=len(bodies),
                )
            else:
                context["body_composition"] = UnavailableSummary(reason="no Body Composition saved yet")
        if "blood_marker_summary" in allowed:
            bloods = blood_markers_history(self.db, member_id)
            if bloods:
                blood = bloods[0]
                context["blood_markers"] = BloodMarkerSummary(
                    in_range=dict(blood.results.get("in_range", {})), classification=dict(blood.results.get("classification", {})),
                    recommendation_state=str(blood.results.get("recommendation", {}).get("state", "none")),
                    completed_month=_month(blood.completed_at), attempts=len(bloods),
                )
            else:
                context["blood_markers"] = UnavailableSummary(reason="no Blood Test Markers saved yet")
        if "health_assessment_summary" in allowed:
            longer = health_assessment_history(self.db, member_id)
            if longer:
                now, before = longer[0], (longer[1] if len(longer) > 1 else None)
                went: ResultTrend = ("first" if before is None else "improved" if now.total < before.total
                                     else "higher" if now.total > before.total else "unchanged")
                context["health_assessment"] = HealthAssessmentSummary(
                    total=int(now.total), status=now.status, completed_month=_month(now.completed_at),
                    attempts=len(longer), trend=went)
            else:
                context["health_assessment"] = UnavailableSummary(reason="no Health Assessment saved yet")
        if "simple_quiz_summary" in allowed:
            quizzes = simple_quiz_history(self.db, member_id)
            if quizzes:
                quiz = quizzes[0]
                context["simple_quiz"] = SimpleQuizSummary(
                    yes_count=int(quiz.yes_count), no_count=int(quiz.no_count),
                    previous_yes_count=int(quizzes[1].yes_count) if len(quizzes) > 1 else None,
                    completed_month=_month(quiz.completed_at), attempts=len(quizzes))
            else:
                context["simple_quiz"] = UnavailableSummary(reason="no Simple Quiz taken yet")
        if "mood_summary" in allowed:
            context["mood"] = self._mood_summary(member_id)
        if "food_pattern_summary" in allowed:
            context["food_pattern"] = self._food_pattern_summary(member_id)
        context.update(self._entries(principal, member_id, allowed, asking, photos_of))
        return MemberContext(**context)

    def _entries(self, principal: CurrentPrincipal, member_id: UUID, allowed: list[str], asking: str, photos_of: date | None) -> dict:
        """What they wrote and chose, and their earlier results."""
        today, name = date.today(), principal.first_name
        read = {
            "result_history": (lambda: records.results(self.db, member_id), "no earlier results to compare with"),
            "food_diary_entries": (lambda: records.food_diary(self.db, member_id, today=today, first_name=name), "nothing in the Food Diary in the last 14 days"),
            "mood_entries": (lambda: records.moods(self.db, member_id, today=today, first_name=name), "no moods logged in the last 14 days"),
            "food_choices": (lambda: records.food_choices(self.db, member_id, first_name=name), "no foods picked in Food Choices yet"),
            "meal_plans": (lambda: records.meal_plans(self.db, member_id, first_name=name), "no meal plans saved yet"),
            "meal_photos": (lambda: self._meal_photos(member_id, today, name, asking, photos_of), "no meal photos in the last 14 days"),
        }
        return {FIELDS[scope]: found() or UnavailableSummary(reason=reason) for scope, (found, reason) in read.items() if scope in allowed}

    def _meal_photos(self, member_id: UUID, today: date, name: str | None, asking: str, photos_of: date | None) -> MealPhotos | None:
        return records.meal_photos(self.db, member_id, self.media, today=today, first_name=name, asking=asking, photos_of=photos_of) if self.media is not None else None

    # ---- deterministic aggregation -------------------------------------------
    # Raw rows -> VEYE arithmetic -> a short structured summary -> the model.
    # A figure is always Veye's: the model is given it and never works it out.

    def _mood_summary(self, member_id: UUID):
        from app.mood.models import MoodEntry
        from app.mood.service import compute_stats

        entries = (self.db.query(MoodEntry).filter(MoodEntry.member_id == member_id)
                   .order_by(MoodEntry.entry_date.desc()).all())
        if not entries:
            return UnavailableSummary(reason="no moods logged yet")
        today = date.today()
        cutoff = today - timedelta(days=29)
        window = [e for e in entries if cutoff <= e.entry_date <= today]
        stats = compute_stats(entries, today=today)

        # Trend: this 30-day balance against the 30 before it. Described as
        # steadier or lower, never as better or worse — a mood is not a score
        # and Veye does not grade it.
        earlier_cut = cutoff - timedelta(days=30)
        earlier = [e for e in entries if earlier_cut <= e.entry_date < cutoff]
        trend: MoodTrend = "too_few"
        if len(window) >= 3 and len(earlier) >= 3:
            now_balance = _balance(window)
            was_balance = _balance(earlier)
            if now_balance is not None and was_balance is not None:
                trend = "steadier" if now_balance > was_balance + 4 else "lower" if now_balance < was_balance - 4 else "unchanged"

        counts = Counter(e.mood for e in window)
        return MoodSummary(
            days_logged_30d=len(window),
            distribution_30d=dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))),
            most_common=counts.most_common(1)[0][0] if counts else None,
            balance_score=stats.balance_score, balance_entries=stats.balance_entries,
            balance_window_days=stats.balance_window_days, trend=trend,
            day_streak=stats.day_streak,
            latest_month=entries[0].entry_date.strftime("%Y-%m"),
        )

    def _food_pattern_summary(self, member_id: UUID):
        from app.food.models import FoodDiaryDay, FoodDiaryEntry

        today = date.today()
        cutoff = today - timedelta(days=29)
        entries = (self.db.query(FoodDiaryEntry)
                   .filter(FoodDiaryEntry.member_id == member_id,
                           FoodDiaryEntry.entry_date >= cutoff, FoodDiaryEntry.entry_date <= today).all())
        saved = (self.db.query(FoodDiaryDay)
                 .filter(FoodDiaryDay.member_id == member_id,
                         FoodDiaryDay.entry_date >= cutoff, FoodDiaryDay.entry_date <= today).count())
        plans, assigned = _meal_plan_counts(self.db, member_id, today)
        if not entries and not plans:
            return UnavailableSummary(reason="no food diary entries or meal plans saved yet")

        days = {e.entry_date for e in entries}
        buckets = Counter(meal_bucket(e.meal_time) for e in entries)
        logged = len(days)
        logging: HowOften = ("most_days" if logged >= 20 else "some_days" if logged >= 8
                             else "occasional" if logged >= 1 else "none")
        return FoodPatternSummary(
            entries_30d=len(entries), days_logged_30d=logged, days_saved_30d=saved,
            entries_per_logged_day=round(len(entries) / logged, 1) if logged else None,
            common_meal_times=[name for name, _ in buckets.most_common(3)],
            logging=logging, meal_plans_saved=plans, plan_assigned_within_7d=assigned,
        )


def _balance(entries) -> int | None:
    """The client's Balance formula over an arbitrary window."""
    from app.mood.service import MOOD_BALANCE

    scores = [MOOD_BALANCE[e.mood] for e in entries]
    return round(sum(scores) / len(scores)) if scores else None


def _meal_plan_counts(db: Session, member_id: UUID, today: date) -> tuple[int, bool]:
    from app.meal_plans.models import MealPlanDay

    rows = db.query(MealPlanDay).filter(MealPlanDay.member_id == member_id).all()
    soon = any(r.assigned_date is not None and today <= r.assigned_date <= today + timedelta(days=7) for r in rows)
    return len(rows), soon
