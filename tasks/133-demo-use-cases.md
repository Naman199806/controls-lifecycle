# 133 Demo use cases grounded in public data: five stories a plant manager or investor can click through

Why (investor call, Dec 9): "Show data and case studies; say exactly what problem it solves." Until a pilot runs, the demo must tell five believable stories built on real public facts, clearly labelled as demo scenarios.

This brief OWNS: `data/benchmarks/sources.yml` (new) + a loader test, the demo seed additions for the five scenarios (`scripts/seed_demo.py` sections you add, and the web mock seed under `apps/web/lib/mock/**` scenario files you add), `apps/web/app/use-cases/**`, `apps/web/features/use-cases/**`, `tests/e2e/test_demo_use_cases.py`, `tests/browser/specs/use-cases.spec.ts`, `docs/demo/use-cases.md`, `docs/screenshots/133/**`. No migration.

## The five use cases (each: the situation, what Racklore shows, the result in minutes and dollars, the sources)
1. **Night-shift filler stop, owner away.** Fault E-101 at 2 a.m.; line main has the saved fix from last month; the tech fixes it from the floor app in 18 minutes instead of waiting for the owner. Dollars from the line's downtime cost setting.
2. **Discontinued Ethernet bridge.** 1756-ENBT installed, discontinued Dec 31, 2021 (Rockwell), no spare on the shelf; Racklore flags it ahead, shows 1756-EN2T as the functional replacement to check, and opens a project.
3. **The PLC change nobody approved.** A rung change shows up with no approved change request; the cockpit flags it; the change request is filed after the fact. Ties to the Copia survey figure on code-related downtime.
4. **Retrofit that proves itself.** Filler fixture retrofit: OEE before and after from data (+3.1 points over 10 production days each side), payback shown.
5. **New tech, senior expert retired.** Same fault, answered from line main with cited sources; ties to the Deloitte/MI workforce figures.

## What to build
- `/use-cases`: a page listing the five stories as cards; each opens a guided walkthrough through the real demo screens (deep links into the cockpit, troubleshoot, spares, changes, projects).
- Every number on the page shows its source: a public benchmark (link) or "demo scenario on sample data".
- `docs/demo/use-cases.md`: a 2-minute talk track per story for the founder.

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
