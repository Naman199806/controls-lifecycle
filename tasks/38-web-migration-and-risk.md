# 38 Web: migration plans and risk on screen (the investor demo surfaces)

Own: `apps/web/**` except generated `lib/api/schema.d.ts`.

- Replace every TEMPORARY local type (features/plants/types.ts etc.) with generated types from schema.d.ts
  (the v3 routes are now in the contract). Delete the temporary files.
- Machine page: risk summary from `POST /risk/devices` (band chips, top 5 drivers, each driver expandable to its
  factors with points and reasons), devices table gets a Risk column sortable by score.
- Device page: "Plan migration" button -> candidate input (prefilled from successor links when present) ->
  `POST /migration/plan` -> ranked table (candidate, verdict badge, spares, program refs count) + rendered
  plan_markdown (sanitized markdown renderer, no raw HTML) with rule citations as links. When the API returns warnings
  or AI is unavailable, show the deterministic ranking with a clear "AI plan unavailable" note.
- Plain-language labels: "Verdict comes from cited rules; the plan text is AI-written and cannot change a verdict."
- Mock data for both flows. lint/build/check:api pass.
