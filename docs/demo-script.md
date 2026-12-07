# Five-minute investor demo

Setup before the call: `make up`, `python scripts/seed_demo.py --reset ...` (see
[quickstart](quickstart.md)), browser open at <http://localhost:3000>, signed in as the demo user.
Everything on screen is synthetic.

## 0:00 - The problem (30 s)

"A bottling plant runs on PLCs, drives and I/O from Rockwell Automation, Siemens and Mitsubishi
Electric. When one fails, the line stops and costs, here, twelve thousand dollars an hour. Nobody
knows which installed parts are end of life, or whether the spare on the shelf will actually fit."

## 0:30 - Installed base from files they already have (1 min)

Open **Plants → Demo Plant - Line 3 Bottling**.

"We never connect to the PLCs. We read the project exports engineers already have: a Studio 5000
L5X, a TIA Portal AML, a GX Works2 CSV. Three vendors, fourteen devices, in seconds."

Click **Filler PLC Cell**. Point out catalog numbers, firmware and slots, all parsed, not typed.

## 1:30 - Will the spare fit? (1 min 30 s)

Show the storeroom match for the Filler (`POST /match` in the API docs at <http://localhost:8000/docs>; there is no web page for it yet).

"The storeroom says it has a spare Ethernet module. It's a 1756-ENBT series B; the machine runs a
1756-EN2T. Same family, different part. We flag it: **series mismatch**. That's the 3 a.m. surprise
we prevent."

"The controller and the bowl drive have **no spare** at all. On the most critical machine on the line."

Every match is a deterministic rule with a cited source. No AI decides whether a part is safe to install.

## 3:00 - Lifecycle knowledge with a human in the loop (1 min)

Show the two pending proposals (no review page yet: query `extraction where status = 'pending'`, or describe them from a slide).

"Lifecycle facts come from manuals, vendor pages, even a technician's chat message. AI can propose
them, with the evidence attached. A person approves. Here: 1756-ENBT discontinued, successor
1756-EN2T, from Rockwell's lifecycle page. And 1756-L61, from a chat note, at lower confidence."


## 4:00 - Why it matters (1 min)

"Criticality times downtime cost times lifecycle status gives a ranked list of what to buy or
migrate first. Read-only toward the plant, multi-tenant from day one, vendor-neutral."

Close on the plant page. Questions.

## If something breaks

- Empty plant list: the seed did not run against the stack's database, or you are in dev mode (see quickstart "Known gap").
- Start over: `python scripts/seed_demo.py --reset --database-url ...`
