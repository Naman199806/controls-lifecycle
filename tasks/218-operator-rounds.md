# 218 Operator rounds: clean, inspect, lubricate, tighten

Why: most breakdowns give warnings an operator can see, hear or feel. Plants run daily rounds (CILT, autonomous maintenance) on paper. Racklore should run them on the floor phone, turn every abnormal finding into a ticket, and show which rounds are skipped.

Own: new `features/rounds/**`, `app/floor/rounds/**`, `app/lines/[id]/rounds/**`, API routes, browser specs under your own names. Reuse floor app (205) offline outbox, machine QR (200), tickets (195/203), line book (202) for the controlled standard.

1. **Round templates** per line or machine: ordered checkpoints with type (OK/not OK, reading with min/max and unit, photo required, choice), a photo of what good looks like, and the machine/area. Templates are a controlled line book section type (changes need approval).
2. **Schedule:** per shift, daily or weekly; assigned to a team (200); due list on the floor app.
3. **Doing a round** on the floor app: scan the machine QR to start; big OK/Not OK buttons; readings outside limits or Not OK ask for a note/photo and create a ticket (routed by 200) in one tap; works offline.
4. **Compliance:** done / late / skipped per round and team; abnormal findings per machine over time; link a finding trend to a ticket or project.
5. Tests first: unit tests for limits, due/late rules, finding → ticket; browser specs for doing a round offline, ticket creation, compliance view; phone and tablet.

Done means: web tests, tsc, touched Python tests, your specs (one file at a time, `--workers=1`, or CI). You may do your own integration. Normal PR. Report under 200 words.
