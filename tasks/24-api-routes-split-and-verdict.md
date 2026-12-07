# 24 API: split v2 routes per resource + POST /verdict (rules engine)

Own: `services/api/src/api/routes/v2.py` (split it), new `routes/{storeroom,match,nameplate,copilot,verdict}.py`,
`services/api/src/api/schemas/` (move request/response models out of route files into one module per
resource), their tests. Do NOT edit main.py beyond replacing the single v2 include with the new routers
(that one edit is allowed), core/, ingest.py, or jobs.py.

- No behaviour change for existing endpoints; all existing tests must pass unchanged in assertions.
- `POST /verdict`: body `{installed: Device, candidate: {catalog_number, series?, firmware?, manufacturer?},
  context?: {controller_firmware?}}` -> rules `Verdict` (result, reasons, rule_ids, citations). Uses
  `rules.evaluate_replacement` with `rules.default_rules()`; never AI.
- Tests: verdict compatible / not_compatible / needs_review default with citations present; each split route
  still passes its old tests. Regenerate `contracts/openapi.json` (`python scripts/export_openapi.py`) and
  web types (`npm run gen:api` in apps/web) and commit them.
- Update tasks/api-contract-v2.md? No: list the /verdict contract under Integration notes; lead updates it.
