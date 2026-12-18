# 271 Real-stack journeys for every department

Why: mock mode hides API, permission and database bugs. 266 put two journeys on the real stack; all eight departments need one.

Own: `tests/browser/specs/stack/*.stack.ts` and `tests/stack/**` seed data, plus fixes they uncover.

1. **One real-stack journey per department** (`docs/departments.md`): its most important task end to end, signed in as a seeded person of that department. Assert both what they can do and what they cannot (a refused action shows the right message).
2. **Permissions on the real API:** one test per row of the permission matrix's 'required' approvers, showing the floor holds (for example, quality must approve a recipe change).
3. **Seed:** extend the stack seed with one person per department and the data their journey needs. Synthetic only.
4. **Keep the stack job under 10 minutes**: share sign-in state per role and run in parallel where safe.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Fix bugs at their root in the module that owns them; list anything outside your files under Integration notes. Normal PR, report under 200 words.
