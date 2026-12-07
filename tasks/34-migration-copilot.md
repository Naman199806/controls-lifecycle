# 34 Migration copilot: obsolete device -> ranked replacement plan

Goal: the feature we demo to investors. For an obsolete/at-risk device: candidate replacements, a rules
verdict for each, program impact from the logic map, and an AI-written plan a maintenance lead can act on.

Own: `packages/ai/src/ai/features/migration/**` (new feature), `packages/ai/tests/test_migration.py`,
`services/api/src/api/routes/migration.py` + `schemas/migration.py` + tests, e2e scenario
`tests/e2e/test_migration_flow.py`. Do NOT edit main.py (list wiring), other features, or rules internals.

- Inputs: installed Device, candidate catalog numbers (from successor links / lifecycle proposals / user), the
  LogicMap references for that device (parser.analyze_logic output as plain dicts), storeroom matches.
- Deterministic first: for every candidate call `rules.evaluate_replacement` (the service passes verdicts in;
  the ai feature must NOT import store, and it receives verdicts as data so it never decides compatibility).
  Rank: compatible > needs_review > not_compatible, then by spares on hand, then by fewest program references.
- AI step (LLMClient): writes `plan_markdown` with sections: summary, recommended option and why (citing rule
  ids and sources verbatim from the verdicts), program changes to check (from logic references: routine/rung),
  spares/stocking actions, risks and open questions. It may not upgrade a verdict; a post-check rejects any plan
  text claiming "compatible" for a candidate whose verdict is not compatible (then retry once, else return the
  deterministic plan without AI text and a warning).
- API: `POST /migration/plan` {installed: Device, candidates: [...], logic_refs?: [...], matches?: [...]} ->
  {ranked: [{candidate, verdict, spares, program_refs}], plan_markdown, warnings}. Scope `ai:use`. 503 when AI is
  not configured: still return `ranked` with the deterministic plan.
- Tests with FakeLLM: ranking order, citations carried through, post-check catches an over-claiming plan, AI down
  -> deterministic result. Regenerate contracts + web types.
