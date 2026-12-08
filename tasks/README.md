# Parallel task board

Prompt to paste in each Orca workspace: `Run: git pull origin main. Then read CLAUDE.md and tasks/NN-*.md and do the task.`
Lead-owned (only edited at merge): `parser/__init__.py`, `ai/llm.py`, `ai/fake.py`, `services/*/pyproject.toml`, CI.

## Wave 1 (merged)
01 Siemens AML parser · 02 GX Works parser · 03 Storeroom importer · 04 Ingest API · 05 Web app shell

## Wave 2 (merged except 07)

## Wave 2 detail
| # | Brief | Owns | Model |
|---|-------|------|-------|
| 06 | Schema v2 machine-first + AI provenance | `db/migrations/0002_*`, `db/tests/**` | Sonnet 5.5 medium |
| 07 | AI core: Anthropic client, structured output, evals | `ai/anthropic_client.py`, `ai/structured.py`, `ai/evals/**` | Opus 5.5 medium |
| 08 | Nameplate photo extractor | `ai/nameplate.py` + tests/fixtures | Sonnet 5.5 medium |
| 09 | L5X logic dependency map | `parser/l5x_logic.py` + tests/fixtures | Sonnet 5.5 medium |
| 10 | Copilot with tools | `ai/copilot.py`, `ai/tools.py` + tests | Sonnet 5.5 medium |
| 11 | OpenAI client (second provider) | `ai/openai_client.py` + tests | Sonnet 5.5 medium |

## Wave 3
Shared contract: `tasks/api-contract-v2.md` (lead-owned).
| # | Brief | Owns | Model |
|---|-------|------|-------|
| 07 | (retry) AI core + evals | as above | Opus 5.5 medium |
| 12 | Lifecycle research agent | `ai/lifecycle_research.py` + tests | Sonnet 5.5 medium |
| 13 | Rules engine v0 | `services/rules/**` | Opus 5.5 medium |
| 14 | API v2 endpoints | `services/api/**` | Sonnet 5.5 medium |
| 15 | Web v2 screens | `apps/web/**` | Sonnet 5.5 medium |

## Wave 4 (foundation) — layout is now packages/ + services/ + apps/ (see docs/ARCHITECTURE.md)
| # | Brief | Owns | Model |
|---|-------|------|-------|
| 14 | (still running) API v2 endpoints | `services/api/**` except `api/core/**` | Sonnet 5.5 medium |
| 16 | API platform: request IDs, JSON logs, settings, errors, rate limit, /ready | `services/api/src/api/core/**` | Sonnet 5.5 medium |
| 17 | Contract pipeline OpenAPI -> TS | `contracts/**`, `scripts/`, `apps/web/lib/api/**` | Sonnet 5.5 medium |
| 18 | Worker + job queue (Celery/Redis) | `services/worker/**`, `infra/` | Sonnet 5.5 medium |
| 19 | Error taxonomy across packages | `parser/core/errors.py`, exception classes, `docs/error-codes.md` | Sonnet 5.5 medium |

## Wave 5
| # | Brief | Owns | Model |
|---|-------|------|-------|
| 20 | Jobs API (worker wired into HTTP) | `api/routes/jobs.py`, e2e jobs flow | Sonnet 5.5 medium |
| 21 | packages/store: repositories over Postgres + RLS | `packages/store/**` | Opus 5.5 medium |
| 22 | Auth + tenancy (Supabase JWT, collector API keys) | `api/core/auth.py` | Sonnet 5.5 medium |
| 23 | Web: generated client everywhere, feature folders, ErrorNotice w/ request_id | `apps/web/**` | Sonnet 5.5 medium |
| 24 | API routes split per resource + POST /verdict | `api/routes/*`, `api/schemas/` | Sonnet 5.5 medium |

## Wave 6
| # | Brief | Owns | Model |
|---|-------|------|-------|
| 21 | (still running) packages/store | `packages/store/**` | Opus 5.5 medium |
| 25 | Auth rollout on every route | `api/deps.py` auth, route dependency lines, `api/core/auth.py` | Sonnet 5.5 medium |
| 26 | On-prem collector (Windows service) | `services/collector/**` | Sonnet 5.5 medium |
| 27 | Eval golden sets + runner | `packages/ai/evals/**`, `scripts/run_evals.py` | Sonnet 5.5 medium |
| 28 | Web: async uploads, verdict panel, machine grouping | `apps/web/**` | Sonnet 5.5 medium |

## Wave 7 (pilot readiness)
Shared contract: `tasks/api-contract-v3.md` (lead-owned).
| # | Brief | Owns | Model |
|---|-------|------|-------|
| 29 | API on the database: plants/lines/machines, machine ingest, coverage | new api routes + `api/db.py`, worker job | Opus 5.5 medium |
| 30 | Persistent API keys | migration 0004, `store/api_keys.py`, `routes/api_keys.py` | Sonnet 5.5 medium |
| 31 | Web: sign-in + plant hierarchy | `apps/web/**` | Sonnet 5.5 medium |
| 32 | Containers + staging pipeline (disabled until accounts exist) | `infra/`, Dockerfiles, deploy workflow, Makefile | Sonnet 5.5 medium |
| 33 | Observability: traces, metrics, error hooks | telemetry modules | Sonnet 5.5 medium |

## Wave 8 (core product capabilities)
| # | Brief | Owns | Model |
|---|-------|------|-------|
| 29 | (still running) API on the database | | Opus 5.5 medium |
| 34 | Migration copilot: ranked replacements + cited plan | `ai/features/migration/**`, `routes/migration.py` | Opus 5.5 medium |
| 35 | Lifecycle review queue: AI proposes, human confirms, catalog | `worker/jobs_lifecycle.py`, `routes/review.py`, `store/catalog.py` | Sonnet 5.5 medium |
| 36 | Risk scoring (deterministic, explained, versioned weights) | `rules/risk.py`, `routes/risk.py` | Sonnet 5.5 medium |
| 37 | Demo seed + quickstart + investor demo script | `scripts/seed_demo.py`, `demo/**`, docs | Sonnet 5.5 medium |

## Wave 9
| # | Brief | Owns | Model |
|---|-------|------|-------|
| 35 | (still running) Lifecycle review queue | | Sonnet 5.5 medium |
| 38 | Web: migration plans + risk on screen | `apps/web/**` | Sonnet 5.5 medium |
| 39 | Documents + S3-compatible object storage | `store/documents.py`, `jobqueue/storage_s3.py`, ingest_into_machine | Sonnet 5.5 medium |
| 40 | Tenant onboarding + members + invites | `store/tenants.py`, `routes/tenants.py` | Sonnet 5.5 medium |
| 41 | Independent security review (prove with tests, then fix) | `tests/security/**`, review doc | Opus 5.5 medium |

## Wave 10 (hardening + pilot readiness)
| # | Brief | Owns | Model |
|---|-------|------|-------|
| 42 | Browser test of the investor demo (Playwright) | `tests/browser/**`, data-testids | Sonnet 5.5 medium |
| 43 | Parser robustness against real-world variants | `packages/parser/tests/robustness/**`, proven fixes | Sonnet 5.5 medium |
| 44 | Web: review queue, team, API keys, onboarding | `apps/web/**` | Sonnet 5.5 medium |
| 45 | Load and scale test (100k devices, 10 tenants) | `tests/load/**`, capacity runbook | Sonnet 5.5 medium |
| 46 | Pilot onboarding kit (security overview, questionnaire, collector install, pilot plan) | `docs/pilot/**` | Sonnet 5.5 medium |

## Wave 11: UI/UX (parallel, file ownership is disjoint)
| # | Brief | Owns |
|---|---|---|
| 47 | App shell, dashboard home, login, gallery | layout, `/`, `/login`, `/design`, `components/**`, globals.css |
| 48 | Plants, lines, machines, installed base | those routes + features/plants, installed-base, storeroom, risk |
| 49 | Device page, verdicts, migration, copilot | `/devices` + features/migration, verdict, copilot |
| 50 | Review queue and settings | `/review`, `/settings`, `/invite` + features/review, api-keys, tenants |
| 51 | Onboarding, upload, mobile capture | `/onboarding`, `/upload`, `/capture`, `/auth` + features/capture, ingest |

Wave 12 (after UI review): 52 risk report export, 53 work-order import, 54 catalog bootstrap, 55 mobile walkdown, 56 alerts + weekly digest.

## Wave 12: features (started 2026-12-07)
| # | Brief | Migration |
|---|---|---|
| 52 | Risk report export (PDF + Excel) | none |
| 53 | Work-order import + failure-aware risk | 0011 |
| 54 | Catalog bootstrap pipeline | none |
| 55 | Mobile walkdown | 0012 |
| 56 | Alerts + weekly digest | 0014 |
42 restarted against the redesigned UI.

## Wave 13 (started 2026-12-07)
| # | Brief | Migration |
|---|---|---|
| 57 | Persisted risk + failure history, demo IDs, CI browser job | 0015 if needed |
| 58 | Landing page (apps/landing) | none |
| 59 | Collector Windows installer | none |
| 60 | Guided demo tour | none |
| 61 | Spares recommendations | none |

## Wave 14: pilot-readiness + every asset in the plant (started 2026-12-07)
Taxonomy `data/taxonomy/equipment.yml` + migration 0015 merged first (applied to staging).
| # | Brief | Migration |
|---|---|---|
| 63 | Zero-cost staging deployment (inline jobs, Supabase Storage, free API host) | none |
| 64 | Asset register import (Maximo, SAP PM, Fiix, CSV) + AI normalisation | 0016 if needed |
| 65 | All-equipment catalog and risk | none |
| 66 | OEM manual and spare-parts-list reader | none |
| 67 | Catalog bootstrap for every equipment vendor | none |

## Wave 15 (started 2026-12-07)
| # | Brief |
|---|---|
| 68 | Landing page: every asset |
| 69 | Unified review queue (lifecycle, assets, manual parts) |
| 70 | Equipment risk end to end |
| 71 | Guided pilot flow: sign-up to first report |
| 72 | Pilot kit v2 for every asset |

## Wave 16: the AI line engineer, part 1
| # | Brief | Migration |
|---|---|---|
| 73 | Troubleshooting v1 (fault codes + machine assistant) | 0017 |
| 74 | Robot program and alarm import (FANUC, ABB) | 0018 |
| 75 | MES and downtime import + line KPIs | 0019 |
| 76 | Landing page: the AI line engineer | none |
| 77 | Process parameters and drift (SPC) | 0020 |

## Wave 17: the AI line engineer, part 2 (launch after wave 16 merges)
| # | Brief | Migration |
|---|---|---|
| 78 | Improvement and automation proposals with payback | 0021 |
| 79 | Part and sensor selection assistant | none |
| 80 | Public part lookup | none |
| 81 | MaintainX and Fiix connectors (read-only) | 0022 |
| 82 | Demo story: the AI line engineer end to end (tour v2) | none |

## Wave 18: hands, live data and one brain
| # | Brief | Migration |
|---|---|---|
| 83 | Fixture and bracket generator (build123d templates, DFM checks) | 0023 |
| 84 | Retrofit pack: spare PLC I/O, wiring sketch, BOM | none |
| 85 | OPC UA read-only collector + collector upload API | 0024 |
| 86 | MQTT / Sparkplug B collector + live line status | none |
| 87 | Ask the line: cross-data assistant | none |

## Wave 19: incidents and problem solving
| # | Brief | Migration |
|---|---|---|
| 88 | Incident timeline: live shared troubleshooting record, handovers, summary, action items | 0025 |
| 89 | Problem solving: 3D/8D reports, 5-Why, fishbone, learning loop | 0026 |
| 90 | Cross-integration pass: part availability everywhere, machine/line hubs, deep links | none |
| 91 | Lineside HMI integration: alarm maps, alarm reading, auto incidents, HMI view, QR | 0027 |
| 92 | Fault-to-logic trace: PLC cross-reference with live rung values | none |

## Line-first (founder decision, Dec 8)
Every module works for one line by default; plants are a roll-up of lines.

## Wave 20 (start after the Dec 10 reset)
| # | Brief | Migration |
|---|---|---|
| 93 | Shift handover and daily meeting autopilot | 0028 |
| 94 | PM optimiser + PFMEA link | 0029 |
| 95 | SOPs, one-point lessons, skills matrix | 0030 |
| 97 | PLC change tracking (+ collector alarm wiring) | 0031 |
| 101 | Compliance pack: audit trail, LOTO, IATF/ISO evidence, on-site | 0035 |

## Wave 21
| # | Brief | Migration |
|---|---|---|
| 96 | Hands-free voice on the floor | none |
| 98 | Parts sourcing: RFQ and quote comparison | 0032 |
| 99 | Obsolescence and capex roadmap | 0033 |
| 100 | OEM and integrator portal | 0034 |
| 102 | Simulate proposals before spending | 0036 |

## Wave 22 (founder feedback, Dec 8)
| # | Brief | Migration |
|---|---|---|
| 104 | Role workspaces (engineer / manager / maintenance) + strict Plant › Line › Machine hierarchy | 0037 |
| 105 | Migration center: guided, read-only move from any CMMS/MES/SQL/spreadsheets + playbook | 0038 |
