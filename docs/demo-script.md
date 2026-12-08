# Demo scripts

Two talk tracks. The first follows the guided tour on the demo site (no setup). The second is the
longer walk-through on the full stack, which `tests/browser/specs/demo.spec.ts` follows.

# Three-minute line engineer demo (the guided tour)

For investors and plant managers. Open the demo site, then **Take the tour** (or add `?tour=1` to the
address). Each paragraph below is one step of the tour; press **Next** or the right arrow when you finish
it. Everything on screen is sample data for one made-up line, "Filler line 1" at "Akron Assembly". Read
the numbers off the screen; do not quote them as results from a real plant.

**1. Line KPIs and the top loss (0:00, 25 s).**
"This is one bottling line. OEE, availability, performance and quality are worked out from the MES
exports the plant already has, with the standard formulas, and every number shows its formula. The
biggest unplanned loss this week is cap jams on the Cap press. That's where we start."

**2. The machine behind the loss (0:25, 20 s).**
"Here's the capper. Its risk score adds up criticality, what an hour of downtime costs, lifecycle
status and spares. From here the engineer goes to Troubleshoot and Process."

**3. Fault code, manual page, last time (0:45, 30 s).**
"The screen on the capper shows E-415. We type it in. Safety comes first: lockout and tagout. Then
likely causes, what to check, and the fix steps, each with a number pointing at its source: the
manual's fault table, the manual page with the fix, and the work order from last September, when the
same fault was fixed by replacing the spindle drive. The AI explains; a person decides."

**4. Cap torque drifting (1:15, 30 s).**
"Now the data behind it. Cap torque started creeping up late in the evening, hours before the first
jam. Each flag names the statistical rule that fired, a Nelson rule, with its reference, so a quality
engineer can check it. It went past the upper spec limit before the capper jammed. This is a
fixed rule, not AI."

**5. The part the fix needs (1:45, 20 s).**
"The fix needs drive 22F-D013N104. There's none on the shelf, and the spares list already ranks it
high: failures in the work orders, a mature lifecycle, machines rated high for criticality. Open **Why** to see every reason
and where it came from."

**6. AI suggestions need a person (2:05, 20 s).**
"AI reads manuals and vendor pages and proposes facts, each with a quote and a confidence. None of it
counts until a person confirms it here. AI never says a part is compatible or safe to install."

**7. Share a report (2:25, 20 s).**
"One page for the plant or a machine, highest risk first, every source listed. Print it or save it as
PDF for the maintenance or budget meeting."

**8. The fix, with payback (2:45, 15 s; only when the proposals page is live).**
"Last, the fix as a proposal: AI drafts it, a fixed calculator works out the payback from the line's
own downtime numbers, and a person accepts or rejects it." If the tour ends at step 7, close with:
"Next, this becomes a proposal with its payback, worked out by a calculator, not by AI."

Close (3:00): "We're read-only toward the plant. We never write to a PLC, a robot or the MES. We read
the exports the plant already has."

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

On the machine page, look at the **On shelf** column and the **Spare coverage** card
("1 series mismatch · 2 with no spare").

"The storeroom says it has a spare Ethernet module for ENET_Filler. It's a 1756-ENBT series B; the
machine runs series A. Same catalog number, different hardware. We flag it: **series mismatch**.
That's the 3 a.m. surprise we prevent."

"The controller and the bowl drive have **no spare** at all. On the most critical machine on the line.
And the **Risk** column already ranks them."

Click the **Local** controller (1756-L61) to open its device page. On **Replacement**, press **Check**:
the badge reads "Rule verdict" with its cited rule. On **Migration plan**, press **Plan migration**,
then **Rank candidates**: 1756-L83E and 1756-L81E ranked by the rule engine, with the AI-written plan
labelled "AI suggestion · needs review" (or "AI plan unavailable" when no provider is set up).

Every match is a deterministic rule with a cited source. No AI decides whether a part is safe to install.

## 3:00 - Lifecycle knowledge with a human in the loop (1 min)

Open **Review** in the sidebar to show the two pending proposals, each with its evidence.

"Lifecycle facts come from manuals, vendor pages, even a technician's chat message. AI can propose
them, with the evidence attached. A person approves. Here: 1756-ENBT discontinued, successor
1756-EN2T, from Rockwell's lifecycle page. And 1756-L61, from a chat note, at lower confidence."


## 4:00 - Why it matters (1 min)

"Criticality times downtime cost times lifecycle status gives a ranked list of what to buy or
migrate first. Read-only toward the plant, multi-tenant from day one, vendor-neutral."

Close on the plant page. Questions.

## If something breaks

- The walk-through above is checked in a browser by `tests/browser` (Playwright): `npm test` there
  runs it in mock mode; `DEMO_STACK=1 npm test` runs it against this stack.

- Empty plant list: the seed did not run against the stack's database, or you are in dev mode (see quickstart "Known gap").
- Start over: `python scripts/seed_demo.py --reset --database-url ...`
