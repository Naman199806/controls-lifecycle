# 120 Wrong answers are caught and counted: verify-before-acting, tech feedback, accuracy you can show

Why (buyer panel rerun, Dec 8 2026, same 20 simulated plant buyers): price is no longer the blocker (nobody rejects $6K for the first line) and 18 of 20 would consider the free pilot, but trust is still the top reason to say no (9), habit doubled (6: "a second system next to my CMMS", "techs won't open another app at 2 a.m."), the IT/OT review would eat the 30-day pilot, messy data sounds like months of setup, and the $12K plant cap now reads as too expensive next to $6K per line. The deepest trust fear is "a confident wrong rung or manual page at 2 a.m." This brief makes every answer checkable on the spot, lets techs mark it right or wrong, and turns that into an accuracy number per line that the plant (and the pilot report) can see.

This brief OWNS: `packages/rules/src/rules/answer_checks.py` (new: deterministic checks that a cited rung exists in the parsed program, the manual page exists in the uploaded manual, the part is in the storeroom list) + tests, `packages/store/src/store/answer_feedback.py` (new) + tests, `db/migrations/0052_answer_feedback.sql` (tenant tables, RLS: answer_record (feature, machine, citations JSON, checks JSON), answer_feedback (answer, verdict: right | wrong | partly, what was wrong, by), accuracy_rollup (line, period, counts)), `services/api/src/api/routes/answer_feedback.py` (new) + tests, `apps/web/components/answers/**` (new: `CitedAnswer` with check marks and right/wrong buttons), `apps/web/features/accuracy/**` (new), `tests/e2e/test_answer_accuracy.py`, `docs/screenshots/120/**`. You may edit troubleshoot, fault-trace, voice and chat answer views to use `CitedAnswer` (list them in the PR).

## Work
1. **Check every citation before showing it** (`rules.answer_checks`): the rung exists at that routine and number in the parsed PLC program, the manual page exists and contains the cited text, the part is in the storeroom list with its quantity. A failed check shows "could not verify" in plain words, never a silent answer.
2. **CitedAnswer**: each citation shows its check result and opens the source (rung, page, bin) in one tap; a short "verify before acting" line on anything that changes the machine; big right / wrong / partly buttons, with an optional "what was wrong".
3. **Learning from wrong answers**: a "wrong" verdict with a reason is attached to the machine's knowledge as a correction for review (brief 106), and the same answer is not offered again unchanged.
4. **Accuracy per line**: share of answers marked right, share with every citation verified, trend by week; shown on the line page and as a pilot success criterion and in the day-25 report (brief 115's criteria list gets "cited answers verified").

## Done means
Rules tests for each check against synthetic programs, manuals and storerooms; store/API tests incl. RLS; web tests for CitedAnswer states; e2e: a troubleshoot answer with one bad citation shows "could not verify", a tech marks it wrong, accuracy updates, the correction appears for review. Screenshots.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another brief in this wave (116-120) owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
