# 121 Line Hub: every line has one official place everyone can reach, and personal workspaces that publish into it

Why (founder, Dec 8): "What if the line owner is on vacation or leaves the company? Where are the documents? At 2 a.m. maintenance needs the troubleshooting guide and Racklore has it. It should work like GitHub: the line owner keeps project work in his own window and merges it to the main branch that anyone can access."

Today line knowledge is split across the engineering library (brief 106), machine knowledge (106), SOPs (95), troubleshooting fixes from incidents (88) and personal notes. Some of it waits on one person. This brief makes the line the owner of its knowledge, not the engineer.

This brief OWNS: `packages/store/src/store/line_hub.py` (new) + tests, `db/migrations/0053_line_hub.sql` (tenant tables, RLS: workspace_item (owner, line, kind, title, body or file ref, visibility: private | shared with named people, project id), change_request (line, author, items, target: line main, status: open | approved | changes_requested | merged | closed, reviewers, diff summary), line_steward (line, user, role: owner | backup | reviewer, away_from, away_until), handover (from user, to user, line, items moved, at)), `services/api/src/api/routes/line_hub.py` (new) + tests, `packages/rules/src/rules/review_routing.py` (new: who reviews, deterministic) + tests, `apps/web/app/lines/[id]/hub/**` and `apps/web/app/workspace/**` (new), `apps/web/features/line-hub/**` (new), `tests/e2e/test_line_hub.py`, `tests/browser/specs/line-hub.spec.ts`, `docs/screenshots/121/**`. Reuse brief 106's revision store for released content: published items become library revisions, not a second copy.

## The model (GitHub, in plant words)
- **Line main** (official): troubleshooting guides, SOPs, drawings, FMEAs, settings, contacts, PM notes, machine knowledge. It's versioned, every change has an author and a reason, and anyone on the line can read it at any hour (web, floor app, Teams embed, offline cache on the floor app).
- **My workspace** (draft): each engineer's projects, drafts, notes and experiments, private or shared with named people. Projects can be short-term (this week's fault) or long-term (next year's retrofit).
- **Publish to line** (pull request): pick items from a workspace → a change request with a readable diff and a reason → reviewed → merged into line main as a new revision. Maintenance can suggest an edit to a guide from the floor the same way. Nothing in main changes without a named approver; content that touches safety (LOTO, guarding) always needs the line owner or a safety reviewer.

## Never stuck on one person
1. **Stewards per line**: owner, at least one backup, optional reviewers. A line can't be saved without a backup (warning until one is set).
2. **Away mode**: an owner sets away dates; reviews and questions route to the backup automatically (`rules.review_routing`), and the line page says who is covering.
3. **Leaving the company**: when an admin removes a member, a handover wizard lists everything they own (workspace items on company lines, open change requests, stewardships) and moves it to a chosen person. Nothing is deleted and nothing stays orphaned; a handover record is kept. Removing a member is blocked until handover is done or explicitly skipped by an admin, with a reason.
4. **After hours**: the troubleshoot AI and the Teams bot answer from line main first; draft content is never used in an answer unless the asker owns it, and then it is labelled "draft".

## Also
- Line activity feed: what changed on the line this week, who approved it.
- Search across line main for everyone, and across your own workspace.
- Move existing personal notes and machine-knowledge suggestions into this flow (one-time migration in the store, with tests).

## Done means
Store/API tests incl. RLS (a private workspace item is invisible to others; main is readable by every line member); rules tests for review routing (away, safety content, no backup); e2e: an engineer drafts a guide → publishes → the backup approves while the owner is away → maintenance reads it at 02:00 from the floor app → the engineer leaves → handover moves their drafts to the backup. Screenshots.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
