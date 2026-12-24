# 335 A job is given, not taken

Brief 328 noted it: a person picks their own workspace (`PUT /me/profile`), and the workspace decides their permissions. So any member can make themselves plant manager and do manager-only setup (baseline lock, pilot plans, routing). Company settings are not affected.

Decision made: what a person sees and what a person may do are two things. The view stays their own choice. The permission role comes from the job an owner or admin gave them (330).

1. The permission role is read from the job, not from the chosen view. Add Quality and Controls to the jobs, and a real Operator role that has floor work only (330 maps an operator to Maintenance today).
2. Members who exist now keep exactly what they can do today: a migration writes their current role down as a job. List in the PR anyone who would lose something.
3. A new member without a job gets floor work only, and sees who can give them a job. Never a dead end for the person who created the company.
4. SCIM and SSO role mapping set the job. The permissions page, the role table in the security overview and the invite all use the same names.
5. A test that a member cannot raise their own permissions through any route: call every `own` and `floor` write as a member, and compare what they are allowed to do before and after.

Owns: `store.permissions`, `store.personas`, the jobs in `store.tenants`, the profile and members routes, their screens and tests.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
