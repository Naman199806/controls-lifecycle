# 165 Improvement plan on public data: does Racklore point at what the plant later fixed?

Why (goal doc, blockers 1 and 2; founder: "Racklore should be working towards improving the whole plant"): proving KPIs is table stakes. The pitch is that Racklore tells the plant what to fix next and what it is worth. The brick-plant dataset (Zenodo, heavy clay, before and after a Lean Six Sigma project; brief 160 fetches it into `.public-data/`) lets us test that.

Own: `packages/rules/src/rules/improvement_plan.py` (new), `scripts/public_proof/improvement.py` (new), `docs/public-proof/improvement.json` (new), `packages/ai/src/ai/features/note_translate/` (new, display only), their tests, `tests/e2e/test_improvement_plan.py` (new).

- **Backtest:** run Racklore's existing engines on the BEFORE log only: what-to-fix-first ranking, `rules.repeat_faults`, `rules.suggestions`, `rules.pm_audit` where data allows. `improvement_plan.py` combines them into a ranked plan: problem, where, how often, minutes per day, estimated minutes per day recoverable (state the rule), and the evidence rows.
- **Group operator notes into specific problems** with fixed rules first (normalized text, shared keywords per location), e.g. "dryer exit transfer car slipping, lines 5 and 6" (39 stops before). AI may translate notes for display (Greek here) and label a group in plain words; it never ranks, never sets minutes.
- **Score against what happened:** for each planned item, the AFTER log's minutes per day, the change, and whether Racklore's estimate was close. Claude's first pass, for comparison: broken bricks at the hacking station 28 to 15 min/day by stop category; dryer exit transfer slipping 5.0 to 0.8; silo pistons not starting 2.6 to 0; bent racks at the elevators 3.1 to 3.7 (still open).
- **Catch the traps:** relabelled categories (cutter MECHANICAL FAILURE with "WIRE FAILURE" in notes became a "WIRE FAILURE" stop name after) and changes in note-taking (operators wrote far fewer notes after). Detect both and say so; never count a relabel or a silent note as an improvement.
- **Next moves:** run the same plan on the AFTER log and write the plant's next five improvements.
- Never claim Racklore caused the improvement; it came from the plant's own project. Run twice and diff.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`, `docs/error-codes.md`, `apps/web/components/shell/**`, `apps/web/features/lines/tabs.ts`, `tests/browser/playwright.config.ts`, `.github/workflows/**` (except where this brief owns it), and any file another running brief owns (159 journeys, 162 sidebar, 163 importers, 164 back-up time, 165 improvement plan, 166 real-stack CI).

## Done means
Read `docs/goal-q1-2027.md` first. Tests first, synthetic fixtures only in git, no dataset files committed. Your tests, `pytest packages/parser` and `pytest tests/e2e` pass. Fixed rules decide; AI only explains (FakeLLM in tests). Read-only toward plant systems. Five agents share one 8 GB Windows machine: never run heavy jobs in parallel, browser tests with `--workers=1`, and if memory runs low, stop, say so, and retry later rather than killing other processes. No secret values anywhere. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
