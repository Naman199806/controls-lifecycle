# 330 People have names and jobs

From the first-day journey (items 8 to 11):

1. The members API returns names and emails to people who may see them. "Invited user" is shown only for an invite not yet accepted, with its email.
2. An invite can say Operator, Technician, Supervisor, Engineer or Manager and which line, in one step. The person lands with that job and line set.
3. The home page fits the job from the first sign-in: an operator sees their line, the current stop and the handover, never the file import checklist.
4. The company owner never sees "This page is usually used by Maintenance".
5. Changing someone's job or removing them takes effect on their next request; prove it with two browsers.

Privacy: a member sees names; only owner and admin see emails. Never rank people. Owns: the invite flow (API and web), the members API, the persona defaults and tests. Works with 328's groups if it is merged first.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
