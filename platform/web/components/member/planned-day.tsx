import type { DayPlan } from "@/lib/companion-api";
import styles from "./planned-day.module.css";

/** The day of meals Sprout and the member are putting together. The times and
 *  the foods come from the API (companion/planner.py); nothing is kept in Meal
 *  Planning until Save is pressed. */
export function PlannedDay({ plan, busy, onSave, onStop }: { plan: DayPlan; busy: boolean; onSave: () => void; onStop: () => void }) {
  return (
    <section className={styles.day} aria-labelledby="plannedDayTitle" data-testid="planned-day">
      <h3 className={styles.title} id="plannedDayTitle">Your day so far</h3>
      <ol className={styles.meals}>
        {plan.meals.map((meal, i) => (
          <li key={i} className={styles.meal}>
            <span className={styles.time}>{meal.time || "–"}</span>
            <span><b>{meal.kind}</b><span className={styles.foods}>{meal.foods || "Not decided yet"}</span></span>
          </li>
        ))}
      </ol>
      <p className={styles.note}>Please check it yourself against anything you are allergic to. You can change it later in Meal Planning.</p>
      <div className={styles.actions}>
        <button type="button" className="qr-btn qr-btn--guided" disabled={busy || !plan.can_save} onClick={onSave}>Save to Meal Planning</button>
        <button type="button" className="qr-btn" disabled={busy} onClick={onStop}>Stop planning</button>
      </div>
    </section>
  );
}
