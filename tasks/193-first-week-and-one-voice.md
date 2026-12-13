# 193 First-week nudges, and one voice across the app

Why: new users forget to come back, and the app's buttons, empty states and errors are written by many hands. Both make the product feel unfinished.

Own: a new `features/nudges/**` (preview page under Admin), `docs/voice.md`, and copy-only edits across `apps/web` (strings in components; no logic changes), browser specs under your own names.

1. Nudges preview page: the day-1, day-3 and day-7 messages a new user would get, computed from their data ("Your stop log is 4 days old", "3 fixes are too early to judge", "Results are ready for Filler line 1"), each with its one link. Preview only: nothing is sent.
2. Voice pass: update `docs/voice.md` (plain words, short sentences, verbs on buttons, numbers with units, no blame in errors), then fix every button, empty state and error message that breaks it. List every changed string in the PR (old to new).
3. Errors: say what happened, what to do, and keep the user's input; no codes or stack traces.
4. Tests first: a unit test that scans components for banned phrases from `docs/voice.md` ("Oops", "Something went wrong", "Click here", "Invalid"); specs for the nudges preview.

Done means: web tests, tsc, lint, your specs and `ui-regressions` pass, one file at a time with `--workers=1`. Normal PR. Report under 200 words.
