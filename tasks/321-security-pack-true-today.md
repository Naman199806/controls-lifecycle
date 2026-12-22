# 321 The security pack says what is true today

A plant's IT reads `docs/pilot/security-overview.md` and `security-questionnaire.md` before a pilot. Both have gone out of date, and two gaps they admit are cheap to close.

1. Go through every claim and check it against the code on main. Fix what is stale in either direction (for example export and deletion after 303, collector updates after 302, the analytics table). Each claim links to a file or test that proves it. Never claim more than the code does; no certification claims.
2. A test that fails when a cited file no longer exists.
3. Close the stated `ai:use` gap: asset-list clean-up and the manual parts reader must check it, like the other AI routes.
4. A company switch "AI off": an admin turns it off, every AI route and worker job refuses before anything is sent, screens say so plainly, the change is audited. Rules-based results keep working.
5. SAML SSO and enforced MFA stay listed as not built.

Owns: `docs/pilot/`, the matching trust-pack source, the AI switch (setting, migration, `get_llm_dep` and the worker's equivalent, admin control) and tests. An e2e: switch AI off, call each AI route, assert the fake LLM was never called.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
