# 192 See where new users get stuck

Why: during the first pilots we need to know where people stop: invited but never logged in, logged in but never uploaded, uploaded but never looked at results.

Own: a new `features/adoption-funnel/**` (web), event recording in the API only if `features/adoption` / an events table already exists (otherwise an integration note and local-only events in sample mode), the admin page for it, browser specs under your own names.

1. Product events only, no personal data, no screen recording: invited, first login, first upload, first stop viewed, first fix logged, first result viewed, with tenant, role and timestamp.
2. Admin funnel page: counts and drop-off per step, per plant and per role, last 30 days; click a step to see which accounts are stuck there (by role and line, not names, unless the admin opens the Team page).
3. After first upload and first fix: a one-question "Was this easy?" (1 to 5, optional comment), shown once.
4. An off switch per company in Settings, off means nothing is recorded; documented in `docs/pilot/security-overview.md`.
5. Tests first: unit tests for the funnel counts; specs for the admin page and the off switch.

Done means: web tests, tsc, lint, any touched Python tests, your specs pass, one file at a time with `--workers=1`. Normal PR. Report under 200 words.
