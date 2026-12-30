/* Every member and console route a person can reach, shared by the
   navigation crawl (navigation.spec.ts) and the dark crawl
   (appearance.spec.ts) so the two never disagree about what "every" means. */

export const ADMIN_NAV = [
  { label: "Home", path: "/admin" },
  { label: "Members", path: "/admin/members" },
  { label: "Care Studio", path: "/admin/care" },
  { label: "Assessments", path: "/admin/assessments" },
  { label: "Companion", path: "/admin/companion/conversations" },
  { label: "Requests & Inbox", path: "/admin/requests" },
  { label: "Content", path: "/admin/content" },
  { label: "Insights", path: "/admin/insights" },
  { label: "Settings", path: "/admin/settings" },
];
export const COMPANION_NAV = [
  { label: "Conversations", path: "/admin/companion/conversations" },
  { label: "Knowledge Sources", path: "/admin/companion/knowledge-sources" },
  { label: "Feedback", path: "/admin/companion/feedback" },
  { label: "Settings", path: "/admin/companion/settings" },
];
export const ADVANCED_NAV = [
  { label: "Sprout Preview", path: "/admin/companion/settings/advanced/preview" },
  { label: "AI usage", path: "/admin/companion/settings/advanced/ai-usage" },
  { label: "AI Monitoring", path: "/admin/companion/settings/advanced/ai-monitoring" },
  { label: "Retrieval Diagnostics", path: "/admin/companion/settings/advanced/retrieval-diagnostics" },
  { label: "Safety Analytics", path: "/admin/companion/settings/advanced/safety-analytics" },
  { label: "Provider Status", path: "/admin/companion/settings/advanced/provider-status" },
  { label: "Companion audit", path: "/admin/companion/settings/advanced/audit" },
];
export const MEMBER_NAV = [
  { label: "Dashboard", path: "/app" },
  { label: "Veye Companion", path: "/app/companion" },
  { label: "My Progress", path: "/app/progress" },
  { label: "Mood Tracker", path: "/app/mood" },
  { label: "Food Choices", path: "/app/food-choices" },
  { label: "Meal Planning", path: "/app/meal-planning" },
  { label: "Food Diary", path: "/app/food-diary" },
  { label: "Supplements", path: "/app/supplements" },
  { label: "Fitness", path: "/app/fitness" },
  { label: "Mindfulness", path: "/app/mindfulness" },
  { label: "Resources", path: "/app/resources" },
  { label: "Settings", path: "/app/settings" },
];
export const TRACKERS = ["/app/progress/health-number", "/app/progress/body-composition", "/app/progress/blood-markers", "/app/progress/health-assessment", "/app/progress/simple-quiz"];

/* Nested URLs a person pastes by hand. `{aditya}` is replaced by the seeded member's id. */
export const ADMIN_DEEP = [
  "/admin/members/{aditya}", "/admin/members/{aditya}?tab=assessments", "/admin/members/{aditya}?tab=journal",
  "/admin/members/{aditya}?tab=companion", "/admin/members/{aditya}?tab=requests", "/admin/members/{aditya}?tab=account",
  "/admin/assessments/health_number", "/admin/assessments/body_composition", "/admin/assessments/blood_markers",
  "/admin/assessments/health_assessment", "/admin/assessments/simple_quiz",
  "/admin/requests?view=all", "/admin/requests?view=resolved", "/admin/care?kind=supplement", "/admin/content?group=member_copy",
  "/admin/settings?section=product", "/admin/settings?section=features", "/admin/settings?section=audit", "/admin/settings?section=legal",
  "/admin/settings?section=words", "/admin/settings?section=words&text=self_harm_self", "/admin/settings?section=words&text=sprout_permission",
  // Architecture V2: the Members area's two new views.
  "/admin/members/trends", "/admin/members/invitations", "/admin/finance", "/admin/requests?view=awaiting_reply",
  "/admin/members/prospects", "/admin/members/deletions",
  // 15 Nov 2026: Care Studio's Fitness library.
  "/admin/care/fitness-library", "/admin/care/custom-foods",
  ...COMPANION_NAV.map((n) => n.path), "/admin/companion/settings/guided-experiences", ...ADVANCED_NAV.map((n) => n.path),
];
export const MEMBER_DEEP = [...TRACKERS, "/app/mood", "/app/food-diary", "/app/settings", "/app/companion", "/app/progress",
  // Architecture V2: the consent screen and the saved-result claim page.
  "/app/sharing-request", "/app/saved-result"];
