# 319 Language and floor settings follow the person

Gap (304): language, glove mode and glare mode are saved per browser, so an operator loses them on the next shared tablet. `/floor/stops`, `/floor/changeover` and the app shell are still English.

1. An API route for the signed-in person's language, glove and glare (the `user_locale` table from migration 0060 has no route; extend it if needed). The browser copy is only a cache; the account wins at sign-in. A shared kiosk with nobody signed in keeps its own setting.
2. Spanish for `/floor/stops`, `/floor/changeover` and the parts of the shell a floor user sees. Add them to the coverage test's list.
3. A one-page glossary export (CSV: key, English, Spanish, where it is used) so a Spanish-speaking technician can review it. Mark every Spanish text "not yet reviewed by a person" in the docs, not on screen.

Owns: `apps/web/messages/`, the floor-mode settings, the new route and tests. An e2e: set Spanish on one browser, sign in on another, see Spanish.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
