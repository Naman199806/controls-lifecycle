# 297 A system map new engineers can walk

Why: Racklore is ~950 API paths, 8 packages, 4 services and 300 briefs. A new engineer (or agent) must answer
"where is X, and what else moves if I change it" in two hops, without reading the codebase. We use the ICM
method (Interpretable Context Methodology): folder structure is the architecture, small routing files point to
the content, and every working folder states its contract. The root `AGENTS.md` (catalog) is already written.

Read first: `.claude/skills/icm-architect/SKILL.md` and `.claude/skills/icm-architect/references/system-map.md`.
Follow its System map form. Never move or rename code in this brief: the map cites the tree, it does not copy it.

Own: new `map/**`, new `CONTEXT.md` files (one per package and service listed below), `docs/ARCHITECTURE.md`
(refresh only), and `.github/workflows/map.yml`.

1. **Contracts per folder:** a `CONTEXT.md` in each of `packages/{parser,rules,store,ai,jobqueue,reports,cad,integrations}`,
   `services/{api,worker,collector,plantsim}`, `apps/web`, `db`, `contracts`, `tests`. Each: what it reads, what it does,
   what it writes, what it may import (from `.importlinter`), how it is checked (which CI job), under 60 lines.
2. **map/ (System map form):** `map/AGENTS.md`, `map/CONTEXT.md` (universes live/leftover/ghost and name collisions:
   product word vs code word, e.g. "Handover" tab = `shift` route), `_meta/schema.md`, `_templates/`, `_tools/`
   (copy `index.py`, `links.py` from the skill).
3. **Nouns:** object cards in clusters, each citing `path:line`, status verified with the commit:
   - plant model: tenant, plant, line, machine (asset), department, person and role
   - live data: connection, tag/signal map, reading, edge buffer batch, alarm, stop
   - work: work order, PM, ticket, handover, alert, fix (fault history)
   - numbers: KPI definition, OEE, weekly review, pilot scorecard
   Every card: why this shape, connected to, If you change this (Hits / Does not hit), surfaces (which pages, routes, jobs).
4. **Verbs:** process cards only for flows that run: live data (PLC/OPC UA/MQTT, collector, buffer, ingest API, store, live KPIs),
   file ingest (export, parser, job, store), sign-in and tenancy (JWT/API key, RLS), KPI compute and explain, deploy and rollback.
5. **Change-impact index:** `map/effects/CONTEXT.md` ("changing X? open these cards"), plus what points INTO the repo from
   outside (Netlify, Render, Supabase, GitHub Actions secrets, the collector installer on plant PCs) recorded on the cards they hit.
6. **Refresh `docs/ARCHITECTURE.md`** where it is stale (collector now reads PLCs live, plantsim, integrations, cad, reports).
7. **Check in CI:** `map.yml` runs `python -I map/_tools/links.py` from the repo root on every PR (all links and contract input
   paths resolve) and fails if a package or service has no `CONTEXT.md`.
8. **Walk test:** write `map/walk-test.md` with the 6 cold-walk questions from the skill answered, each with the files you opened.
   Entry file + one hub + one card stays under about 8,000 tokens.

Done means: links check passes locally and in CI, the walk test is answered, no code moved. Normal PR, report under 200 words.
