# 13 Rules engine v0: deterministic compatibility verdicts

Goal: the only component allowed to say a replacement is compatible. Every verdict cites its rule
and source. AI features call this; they never decide compatibility themselves.

Own: everything under `services/rules/` (own pyproject, `src/rules/`, `data/`, tests, README).
Depends on the local `parser` package. Do not edit other services.

Requirements
- Rule data in versioned YAML under `services/rules/data/` with required `source_url` and
  `source_note` on every rule; loader validates (pydantic) and refuses rules without a source.
- `evaluate_replacement(installed: Device, candidate: CandidatePart, context: Context) -> Verdict`
  where Verdict = {result: "compatible" | "not_compatible" | "needs_review", reasons[], rule_ids[],
  citations[{rule_id, source_url, source_note}]}. Default when no rule applies: "needs_review", never
  "compatible".
- Rule kinds for v0:
  1. series_substitution: base catalog + from_series -> allowed to_series (e.g. ENBT /A -> /B), with
     conditions (min controller firmware).
  2. firmware_requirement: module requires controller firmware >= X (compare "20.011" style properly).
  3. keying: if installed module keying is "Exact Match" and candidate series/firmware differ ->
     needs_review with reason; "Disabled"/"Compatible Module" relaxes per rule data.
  4. successor_link: documented successor (from catalog data) -> needs_review unless a
     series/firmware rule also passes ("successor" alone is not proof of drop-in).
- Seed data: a small synthetic-but-realistic set clearly marked `synthetic: true` (tests only);
  production data comes later from the lifecycle agent + human review.
- Tests: each rule kind pass/fail, firmware comparison edge cases, missing source rejected at load,
  no-rule default needs_review, multiple rules combining (any not_compatible wins).
- CI: list the job you need under Integration notes (lead adds it).
