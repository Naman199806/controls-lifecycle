# Racklore (controls-lifecycle): where everything lives

An AI engineer for production lines: it reads plant data (read-only), computes line KPIs with fixed,
cited rules, and helps engineers fix and improve the line. This file only routes; content lives where it points.

## Hard rules (every person and agent)
Read [CLAUDE.md](CLAUDE.md) before changing code: read-only toward plant systems, cited rules decide,
AI only explains, no customer files in git. It stays a full file, not a pointer, because Orca agents load it
by that name (a deliberate break of "one entry file", noted here).

## Where to go
| You want to... | Go to |
|---|---|
| Understand the shape, layers and dependency rules | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| Find what a change hits (nouns, flows, impact) | [map/AGENTS.md](map/AGENTS.md) (system map, brief 297) |
| Run it locally | [docs/quickstart.md](docs/quickstart.md) |
| See every page and who sees it | [docs/module-map.md](docs/module-map.md), [docs/navigation.md](docs/navigation.md) |
| Connect a plant (PLC, OPC UA, MQTT, HMI, SQL) | [services/collector/README.md](services/collector/README.md), [docs/integrations/](docs/integrations/) |
| Change the database | [db/](db/), only through [packages/store/](packages/store/README.md) |
| Change the HTTP API | [services/api/README.md](services/api/README.md), contract in [contracts/](contracts/) |
| Change the web app | [apps/web/README.md](apps/web/README.md) |
| Change a KPI or a verdict | [packages/rules/README.md](packages/rules/README.md) |
| Change AI features | [packages/ai/](packages/ai/) (proposes and explains only) |
| Deploy, roll back, restore | [docs/runbooks/](docs/runbooks/), [deploy/](deploy/) |
| Security, IT review, trust pack | [docs/security/](docs/security/) |
| Pilot playbook and Q1 goal | [docs/pilot/](docs/pilot/), [docs/goal-q1-2027.md](docs/goal-q1-2027.md) |
| Error codes and permissions | [docs/error-codes.md](docs/error-codes.md), [docs/permissions.md](docs/permissions.md) |

## The folders (one job each)
| Folder | Job |
|---|---|
| `packages/` | Libraries: parser, rules, store, ai, jobqueue, reports, cad, integrations |
| `services/` | Deployables: api, worker, collector (on-prem, read-only), plantsim (test plant) |
| `apps/` | web (Next.js product), landing (marketing site) |
| `db/` | Numbered SQL migrations |
| `contracts/` | Generated OpenAPI; web types are generated from it |
| `tests/` | e2e (cross-package), browser (Playwright), perf, pilot |
| `deploy/`, `infra/`, `ops/` | Release, rollback, restore; images; operations |
| `docs/` | Reference docs (the factory) |
| `tasks/` | Briefs, one per unit of work, numbered (the agent pipeline below) |

## How work flows (the agent architecture)
1. The lead architect writes `tasks/NNN-name.md`: why, the files it owns, numbered steps, done-means.
2. One Orca workspace (one agent) builds one brief on its own branch, tests first, and opens a PR.
3. Check: CI runs every suite; the lead integrates, fixes, merges and deploys. Nothing merges red.
Status lives on disk and in git: a brief with a merged PR is done.

Skill for keeping this structure: [.claude/skills/icm-architect/SKILL.md](.claude/skills/icm-architect/SKILL.md).

Read before you write (both text only, source and licence beside them):
- a migration, an index or a slow query: [.claude/skills/supabase-postgres-best-practices/SKILL.md](.claude/skills/supabase-postgres-best-practices/SKILL.md)
- a rule or parser whose result must always add up or come back the same: [.claude/skills/property-based-testing/SKILL.md](.claude/skills/property-based-testing/SKILL.md)
