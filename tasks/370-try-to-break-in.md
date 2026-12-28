# 370 Try to break in

Every plant's IT will ask "has anyone tried to break in?". We have scans, a review (`docs/security-review-2026-12.md`) and tests of single rules. Nobody has gone at the running platform as an attacker would. Do it, against our own stack started locally or in CI. Never against the hosted site, a customer or anyone else's service.

1. Start the full stack (`tests/stack`) with two companies and attack as: a stranger, an operator, an admin of the other company, someone holding a stolen collector key, someone holding an expired or revoked key, someone with a public or shared link.
2. Walk every route in `contracts/openapi.json`, not a chosen list, so a route added next month is attacked too. For each: another company's id in the path, the body, a filter and a cursor. Expect "not found", with nothing in the answer, its timing class or the error text that says the id exists.
3. A collector key may upload to its own connections and nothing more: not read plant data, not change a map, not touch another line.
4. Uploads: huge, deeply nested, zip bombs, a wrong file type, formulas in cells, names with path parts, text that gives the assistant orders. Nothing runs, nothing leaves, memory stays inside its limit.
5. Links and sign-in: guessing, reuse after revoke, a role taken away while signed in, a session after a person is removed.
6. The collector on the plant PC: a false server, a changed update package, a config that points elsewhere. It must refuse, and it must never write toward the plant.
7. Fix what you find when it is small. For the rest: an entry with its severity and a failing test marked as expected to fail. Never publish how to abuse an open hole: the PR says what and where, not the steps.
8. The walk of item 2 runs on every PR, under 5 minutes; the rest weekly. The IT security pack gets one honest paragraph: what we tried ourselves, when, what was found and fixed, and that no outside company has tested it yet.

Owns: `tests/security/break_in/`, its workflow, the paragraph in the security overview. Small fixes anywhere, each with its test and listed in the PR. No new dependency without a pinned version. No migration unless a fix needs one: then 0370.

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures of every page touched, English and Spanish, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
