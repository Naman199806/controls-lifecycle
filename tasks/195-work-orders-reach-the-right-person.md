# 195 Work orders that reach the right person

Why: today a work order can be assigned by hand, but nobody owns a machine, nothing routes itself, and nobody knows if the person saw it. In a plant a ticket that sits unassigned on nights is lost downtime.

Own: `features/work-orders/**`, a new `features/ownership/**`, the matching API routes/tables in `services/api` only for work-order ownership and assignment, browser specs under your own names. Agents for 196 to 199 run in parallel: stay in your files; anything shared goes in "Integration notes".

1. **Who owns what.** On each line, set an owner per machine (or per area) for each shift, plus a backup and a role (maintenance, line owner). Default: the line owner. Editable on the line's Team page; shown on the machine page.
2. **Auto-assign.** A work order made from a stop, alarm, PM or "Act on this" goes to the machine's owner on the current shift; if none, the backup; if none, the line's maintenance lead. Show "Assigned to Priya (owner of Filler, night shift)" so the reason is visible. Fixed rules only, no AI.
3. **Accept, hand back, reassign.** The assignee can Accept or Hand back with a reason; anyone with rights can Reassign with a reason. Every change is in the order's history (who, when, why).
4. **Not picked up = escalate.** If a high-priority order isn't accepted in 30 minutes (setting per plant), it moves up to the backup, then the lead, and shows in the inbox. Notifications in-app; email/SMS only as a preview unless a channel is configured (nothing sent from demo).
5. **My work and workload.** "My work" lists my orders by priority and due time; a Workload view shows open orders per person per shift so a manager can rebalance by dragging or with Reassign.
6. **Filters and bulk.** Filter by owner, shift, "unassigned", "waiting to be accepted"; bulk reassign.
7. Tests first: unit tests for the routing rules (shift, backup, lead, escalation timer); e2e for create-from-stop to accepted; browser specs for assign, hand back, escalate, workload; phone 390px works.

Done means: web tests, tsc, lint, touched Python tests, your specs (one file at a time, `--workers=1`). Normal PR. Report under 200 words.
