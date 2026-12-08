# 68 Landing page: every asset in the plant

Why: the product now covers every machine (compressors, robots, CNC, tools, instruments), not only PLCs. The landing page still says PLC-only.

Own: `apps/landing/**`, `docs/screenshots/68/**`. Use the vendored skill `.claude/skills/ui-ux-pro-max` (read its SKILL.md) for any new section; keep the current look, Lighthouse ≥ 95.

- Hero: "Find the obsolete equipment and parts in your plant before they fail." Subhead: Racklore reads your asset list, PLC projects and OEM manuals and shows the lifecycle status of every machine and spare part, with the source of each fact.
  The rack-scan animation stays and gains a second scene that cycles every few seconds: a plant asset list (compressor Atlas Copco GA37, robot FANUC R-2000iC, CNC Haas VF-2, torque tool, gauge) getting status pills. Static under reduced motion.
- Facts strip: "Any vendor · Asset lists from Maximo, SAP PM, Fiix · PLC projects · OEM manuals · Read-only · Every fact cited".
- How it works: 1) Import your asset list (or PLC project, or manual) 2) See risk for every machine and part 3) Plan replacements and spares.
- Product tour: add tabs for Asset import and Manuals using `docs/screenshots/64` and `66`.
- FAQ: add "Which equipment and vendors?" and "We have no PLC files. Can we still use it?". Keep the waitlist form unchanged.
- Honest copy: no customer logos, no invented numbers; vendor names in full.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS),
`packages/store/src/store/__init__.py`, `docs/error-codes.md`, `data/taxonomy/equipment.yml`, and any file another wave-15 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward plant systems. AI proposes, a person confirms, fixed rules decide. No LLM or network in tests. Commit, push, open the PR. Final report under 200 words.
