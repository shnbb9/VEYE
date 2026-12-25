/** sessionStorage keys that carry the onboarding result gate into sign-up
 *  (per-tab, cleared once the account exists; never sent anywhere else). */
export const PREFILL_EMAIL_KEY = "veye_prefill_email";
export const PENDING_ANSWERS_KEY = "veye_pending_answers";
/** The assessment in progress (question reached + answers so far), so a
 *  refresh or a discarded tab resumes it. Separate from PENDING_ANSWERS_KEY,
 *  which sign-up reads as a finished assessment. */
export const ASSESSMENT_PROGRESS_KEY = "veye_assessment_progress";
