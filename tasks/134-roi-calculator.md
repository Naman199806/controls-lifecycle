# 134 Downtime cost and ROI calculator: the problem in dollars, on the site and in the app

Why (investor call, Dec 9): "Be specific about the problem: efficiency, revenue." A plant manager should see what downtime costs them and what Racklore could save, with every assumption visible.

This brief OWNS: `packages/rules/src/rules/roi.py` (new, deterministic) + tests, `services/api/src/api/routes/roi.py` (public, rate-limited, no auth, no storage) + tests, `apps/landing/roi.html` + its script and tests under `apps/landing/tests/`, `apps/web/app/roi/**` and `apps/web/features/roi/**` (in-app version prefilled from the line's real downtime data), `data/benchmarks/**` only if brief 133 has not created `sources.yml` yet (coordinate: add, never rewrite), `tests/e2e/test_roi.py`, `docs/screenshots/134/**`. No migration.

## Inputs and math (all shown on screen)
- Industry (sets a default cost per hour from a cited source, editable), or the plant's own cost per downtime hour.
- Unplanned stops per month, average minutes to fix, share of stops that are repeats, lines.
- Racklore effect, as editable assumptions with conservative defaults: minutes to fix reduced by 20%, repeat stops reduced by 25%. Label them "assumption, adjust to your plant"; never present them as measured results.
- Output: downtime cost per year today, estimated saving per year, Racklore price for that many lines (from `rules.pricing`), payback in weeks, and a sensitivity line ("at half these effects: …").
- A "Download as PDF" one-pager for the budget holder.

## Rules
No guarantees, no "up to" claims without a source. The landing page links to the cited sources. No cookies or tracking.

## Public benchmark sources (use these; cite them in `data/benchmarks/sources.yml` with URL and access date)
| Figure | Source |
| --- | --- |
| Unplanned downtime costs the world's 500 largest companies about $1.4 trillion a year, 11% of revenue (8% in 2019) | Siemens, The True Cost of Downtime 2024: https://assets.new.siemens.com/siemens/assets/api/uuid:1b43afb5-2d07-47f7-9eb7-893fe7d0bc59/TCOD-2024_original.pdf |
| Automotive: $2.3 million per hour of downtime; FMCG/CPG: about $36,000 per hour | Siemens TCOD 2024 (FMCG figure via Siemens blog summary, July 2024: https://blog.siemens.com/2024/07/the-true-cost-of-an-hours-downtime-an-industry-analysis/) |
| Most industrial respondents put sudden downtime at $10,000 to $500,000 per hour | ABB news release: https://new.abb.com/news/detail/129763 |
| About half of downtime in surveyed large manufacturers tied to industrial code changes, code confusion or PLC issues | Copia Automation survey, reported by DevOps.com: https://devops.com/?p=171518 |
| User error causes 23% of unplanned downtime in manufacturing (9% in some other sectors) | ServiceMax / Vanson Bourne, reported by CTE: https://ctemag.com/node/26528 |
| 1756-ENBT discontinued Dec 31, 2021; functional replacement 1756-EN2T | Rockwell Automation product page: https://www.rockwellautomation.com/en-us/products/details.1756-enbt.html |
| US manufacturing may need 3.8 million workers 2024-2033; about 1.9 million could stay unfilled | Deloitte and The Manufacturing Institute, 2024: https://www2.deloitte.com/us/en/pages/about-deloitte/articles/press-releases/us-manufacturing-could-need-new-employees-by-2033.html |

Rules for these figures: quote each with its source and year, never round them up, and keep industry figures tied to their industry (do not use the automotive figure for a packaging line). Anything Racklore-specific in the demo (minutes saved, OEE gain) is labelled "demo scenario on sample data".
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `apps/web/app/machines/[id]/page.tsx`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature (for example `CockpitOut`) so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
