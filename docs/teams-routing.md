# Teams, routing and access (brief 200)

Role decides what you see; team decides what lands on you. No AI decides routing.

- **Rules**: fixed, admin-editable, first match wins. Kind and/or fault pattern (`F-4*`) -> team -> person: the machine owner on the current shift, then the backup, then the team lead. The reason is stored on the ticket (`ticket.routing.reason`) and shown on it.
- **Queues**: unassigned first, then priority, then due. Take, hand back (reason), reassign (lead or admin, reason): all in the ticket history.
- **Escalation**: a high or urgent item nobody accepted in `escalation_minutes` (per plant, default 30) goes to the backup, then the lead, then the line owner, one step per window. `POST /plants/{id}/routing/escalate` runs it; the web demo ticks it in the browser.
- **Hand-offs**: "Needs Quality sign-off" keeps the context and returns the item to the asking team when released; "Send to Rework" moves it. An item cannot close while a sign-off is open (`TICKET_SIGNOFF_REQUIRED`).
- **Access outside the desk**: phone My work, a QR page per machine, the shift board (read-only, no login, per-plant revocable token), a guest link for one ticket (read and comment, at most 14 days). Only a SHA-256 of each token is stored. Restricted tickets are never shared by link.
- **Notifications**: in-app always. Email, SMS and Teams or Slack are a preview behind per-plant switches; nothing is sent from the demo.
- **CMMS**: a ticket links a CMMS number only. Nothing is written to the CMMS or any plant system.

Code: `apps/web/features/action-routing` (rules, escalation, actions), `apps/web/features/teams` (queues, board, QR, links), `packages/store/src/store/routing.py`, `services/api/src/api/routes/routing.py`, migration `0200_teams_routing.sql`.
