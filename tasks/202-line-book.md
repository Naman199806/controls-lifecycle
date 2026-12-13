# 202 Line book: one shared page per plant, line and machine, with approvals for changes

Depends on 195 (tickets) and 200 (teams). Start after both are merged.

Why: the important facts about a line (contacts, shift pattern, recipes, settings, safety rules, quality specs, how-tos) live in binders, shared drives and people's heads. Everyone in the plant needs one place to read them, anyone should be able to add general information, and any change to how the line is run must be approved by the teams it affects. Inspiration: Confluence pages. Make it Racklore: tied to plant, line, machine; reuses Management of change (brief 125), SOP sign-offs (brief 95) and teams (200).

Own: new `features/line-book/**`, `app/book/**`, `app/lines/[id]/book/**`, `app/machines/[id]/book/**`, API routes/tables for pages, sections, versions, change requests in `services/api` (reuse `routes/moc.py` approvals, don't build a second approval engine), browser specs under your own names.

## Decisions (fixed)
- **One book per plant**, with a page per plant, per line and per machine, plus free pages (e.g. "Night shift handbook"). Everyone in the plant can read every page (Restricted pages as in 195).
- **Two kinds of sections**, decided by section type, not by who edits:
  - **General** (no approval): contacts, notes, how-to tips, photos, lessons learned, links, FAQ, announcements. Saved and published at once; every edit in history with who and when; anyone can revert.
  - **Controlled** (approval needed): machine settings and setpoints, recipes/changeover parameters, safety rules and LOTO points, quality specs and inspection limits, SOP steps, PLC/program versions, spare part substitutions, BOM. Editing creates a **change request**; the page shows the current approved version until approval.
- Admins can mark any section type General or Controlled per plant; default list above. Turning a section from Controlled to General itself needs approval.
- **Approval matrix** per section type (editable by admin), e.g. settings → Controls + Production + Quality; safety → EHS + Production; quality spec → Quality + Engineering; recipe → Production + Quality; BOM/substitution → Maintenance + Engineering. Approvers come from team leads/members in 200. All required teams must approve; any can reject with a reason or ask for changes.
- **Fixed rules only**; AI may summarise a change or draft text, never approves and never marks something safe.

## Build
1. **Page:** title, place (plant › line › machine), owner, last updated, sections in order. Section types: rich text, table (e.g. setpoints with unit, min, max), checklist, image/file gallery, contacts, links to tickets/projects/SOPs/manuals. Templates for line page and machine page (pre-filled from 196 line setup and 197 machine record, not duplicated: those show live).
2. **Edit:** inline editing per section; general sections save directly; controlled sections open "Propose a change": edited copy, side-by-side diff (old vs new, changed table cells highlighted), reason, impact (which lines/machines/shifts), effective date, linked ticket or project.
3. **Change request flow** (via MOC 125): Draft → In review → Approved → Published (on effective date) or Rejected / Changes requested. Each required team shows its state; comments thread on the request (same comment component as 195); reminders and escalation via 200 notifications.
4. **After publish:** version number bumps; old versions viewable with diff; people on that line's teams get "Changed: Filler 2 fill-volume setpoint" and, for safety/SOP/setting changes, must acknowledge "read and understood" (tracked like SOP sign-offs 95); line page shows "2 people haven't acknowledged".
5. **Common panel:** a "Line book" entry in the sidebar for every role and a "Key facts" card on each line and machine home: the 6–8 most important fields (owner, shift contacts, current recipe, safety notes, open change requests). Plant-wide pages list with search (Ctrl K finds page and section text), recently changed, pending approvals ("Waiting for you"), announcements.
6. **Audit:** full history export (CSV/PDF) of who changed, who approved, when published; nothing ever hard-deleted.
7. **Read-only toward plant systems:** an approved setpoint change is a record and an instruction to people; Racklore never writes it to a PLC or MES.
8. Phone: read and comment fully; propose a change with photo; approve/reject with reason.

## Tests first
Unit tests for general vs controlled rules, approval matrix resolution, all-teams-required, effective-date publish, acknowledgement tracking, Controlled→General needs approval; API tests for versions, diffs, permissions; e2e: general note edit publishes at once; setpoint change → 3 teams approve → published → operators acknowledge; reject path; browser specs for page view, edit, diff, approvals inbox, phone 390px.

Done means: web tests, tsc, lint, touched Python tests, your specs (one file at a time, `--workers=1`). Normal PR. Report under 200 words.
