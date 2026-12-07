# 36 Risk scoring: deterministic, explainable risk per device and machine

Own: `packages/rules/src/rules/risk.py` (+ tests), `services/api/src/api/routes/risk.py` + `schemas/risk.py` + tests.
Do NOT edit other rules modules or main.py (list wiring).

- `score_device(device, lifecycle_status, spares: Match, machine_criticality 1-5, downtime_cost_per_hour?) -> RiskScore`
  {score 0-100, band low/medium/high/critical, factors: [{name, points, reason}]}. Every point is explained.
  Factors: lifecycle (active 0, active mature 10, end of life 30, discontinued 45, unknown 15), spares (exact >=1: 0,
  series mismatch: 15, none: 30), criticality multiplier, firmware age if known, inhibited module note (0 points, info).
  Weights in a versioned YAML (`rules/data/risk_weights.yaml`) with a `version`; score output includes the version.
- `score_machine(device_scores) -> MachineRisk` (max + count by band + top 5 drivers).
- API: `POST /risk/devices` (devices + optional lifecycle + matches + criticality) -> scores; scope `rules:read`.
  (Persisted versions come later with the store.)
- Tests: each factor, band edges, version recorded, machine roll-up, determinism (same input same output).
  Regenerate contracts + web types.
