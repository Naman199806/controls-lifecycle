# rules: replacement compatibility engine (v0)

This engine is deterministic. Every verdict cites the rule data behind it. No LLM is used anywhere in this package.

```python
from rules import evaluate_replacement, CandidatePart, Context, load_rules

verdict = evaluate_replacement(
    installed_device,                                  # parser.l5x.Device
    CandidatePart(catalog_number="1756-EN2T/D", firmware="11.001"),
    Context(controller_firmware="20.011"),
    rules=load_rules(include_synthetic=True),          # default: real (non-synthetic) data only
)
verdict.result      # "compatible" | "not_compatible" | "needs_review"
verdict.reasons     # ["[rule-id] ...", ...]
verdict.rule_ids
verdict.citations   # [{rule_id, source_url, source_note, synthetic}]
```

## Rule data

Rule data is versioned YAML in `data/`, validated with pydantic.

- Each file sets `schema_version: 1`, a `data_version` and a `synthetic` flag.
- Every rule must have a `source_url` (http/https) and a non-blank `source_note`. The loader rejects a file that breaks this.
- Unknown fields, unknown rule kinds and duplicate ids are also rejected.

`load_rules()` skips files marked `synthetic: true`. The only data so far is `seed_v0.synthetic.yaml`, so the default rule set is empty and every verdict is `needs_review`. That is intended until real data with real sources is added.

| kind | meaning |
|---|---|
| `series_substitution` | Same catalog, series `from_series` → one of `to_series`. Optional `min_controller_firmware` and `min_candidate_firmware` (not met gives not_compatible; unknown gives needs_review). |
| `firmware_requirement` | The candidate catalog (optionally a single series) needs controller firmware ≥ `min_controller_firmware`. |
| `keying` | When the module's electronic keying matches `keying` and the series or firmware changes, `on_change` applies: `needs_review`, `not_compatible`, `allow` or `allow_newer`. |
| `successor_link` | `catalog` → `successor_catalog`. On its own this gives needs_review. It is compatible only when a series or firmware rule also passes. |

Firmware is compared numerically by component: `20.011 == 20.11 > 20.2`, `9.5 < 10.1`, and `20 == 20.0`. Unparseable firmware gives needs_review.

## How results combine

The checks run in this order:

1. Any `not_compatible` gives **not_compatible**.
2. Otherwise, any `needs_review` gives **needs_review**.
3. Otherwise, the result is **compatible** if a series substitution passed, or if a successor link and a firmware requirement both passed.
4. Anything else is **needs_review**. This includes the case where no rule applies, so the default is never compatible.

## Dev

```
py -3.12 -m venv .venv
.venv/Scripts/python -m pip install -e ../parser -e ".[dev]"
.venv/Scripts/python -m pytest -q
```
