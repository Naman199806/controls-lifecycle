# 195 Every action item reaches the right team and person

Why: a plant is not three roles. Quality, controls, maintenance technicians, rework, production and engineering each own different actions. Today Racklore has one role control (line owner, manager, maintenance) and work orders assigned by hand. Nothing says "this belongs to Controls on nights", and people outside the app never see their items.

Own: `features/work-orders/**`, new `features/teams/**` and `features/action-routing/**`, `features/roles/**` and `components/shell/nav-items.ts` only for the two new roles, API routes/tables in `services/api` for teams, action items and assignment, browser specs under your own names. Agents for 196 to 199 run in parallel: stay in your files; shared changes go in "Integration notes".

## Decisions (fixed)
- **Role** decides what you see (navigation, permissions). **Team** decides what lands on you. A person has one role and can be on several teams.
- Add two roles to the existing three: **Quality** (sees plant, quality holds, rework, incidents, improve) and **Controls** (sees plant, PLC changes, what changed, data and connections). Technicians use Maintenance. Follow brief 183's pattern: one role control, per-role nav, hidden-not-blocked banner.
- Default teams per plant: Maintenance, Controls, Quality, Rework, Production, Engineering. Admins can rename, add or remove.

## Build
1. **Action items, one model.** Kinds: work order, quality hold, rework job, controls check (PLC/program/sensor), follow-up (from a fix check, meeting or handover). Each has line, machine, kind, priority, due, team, assignee, status, history. Existing work orders become the "work order" kind; nothing lost.
2. **Routing rules (fixed, visible, editable by admin).** Kind + machine + shift → team → person:
   - fault code families map to a team (e.g. drive/servo/PLC faults → Controls; mechanical → Maintenance; reject rate or spec deviation → Quality; parts on hold → Rework);
   - inside the team, the owner of that machine on the current shift, then backup, then team lead;
   - the reason is shown: "Controls · Ravi (owns Capper, night shift) · rule: servo fault F-4xx".
   No AI decides routing; AI may suggest a kind, a person confirms.
3. **Team queues.** Each team has a queue page: unassigned first, then by priority and due. Team members can take an item; leads can assign. Accept / hand back with reason / reassign with reason, all in history.
4. **Escalation.** High priority not accepted in 30 minutes (per-plant setting): backup, then lead, then the line owner; shows in the inbox.
5. **Hand-offs between teams.** "Needs Quality sign-off" or "Send to Rework" moves an item to another team's queue with the context kept; the item can't close until required sign-offs are done (e.g. quality hold needs Quality to release).
6. **How people outside the desk get their items:**
   - phone view of "My work" (works at 390px, big buttons, offline-tolerant read);
   - a QR code per machine: scan to see and take that machine's open items;
   - a shift board (TV/kiosk URL, read-only, no login on the screen itself; per-plant token that an admin can revoke) showing open items by team;
   - notifications: in-app always; email, SMS and Microsoft Teams/Slack messages as a preview with a per-plant switch, sent only when a channel is configured, never from the demo;
   - a daily or per-shift digest per team (same channel rules);
   - guest link for an outside OEM tech or contractor: one item, read and comment, expires.
   Racklore stays read-only toward CMMS: items can be exported or linked to a CMMS ticket number, never written into the CMMS.
7. **Workload.** Open items per person and team per shift; a manager can rebalance.
8. Tests first: unit tests for routing (fault family, shift, backup, lead, escalation timer, required sign-off); e2e: stop with a servo fault → Controls item → accepted → sent to Quality → released; browser specs for team queue, take/hand back, QR page, shift board, guest link expiry, the two new roles' nav, phone 390px.

Done means: web tests, tsc, lint, touched Python tests, your specs (one file at a time, `--workers=1`). Normal PR. Report under 200 words.
