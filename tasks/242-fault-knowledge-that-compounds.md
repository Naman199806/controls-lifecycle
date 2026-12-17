# 242 Fault knowledge that compounds

Why: every closed ticket, captured fix (capture), fault trace and troubleshoot session holds know-how. When the same fault comes back on the same or a similar machine, the tech should see "last time this happened, here's what fixed it, in how long", with the source linked. Today they mostly have to search for it.

Own: new `features/fault-history/**`, `packages/rules/src/rules/fault_match.py`, `services/api/src/api/routes/fault_history.py`, store module `fault_history.py`, migration `0242_fault_history.sql`, and specs under your own names. Read from tickets (203), capture, fault-trace, troubleshoot, machines and alarms. Add a panel to those pages through their extension points; put any change to their own files under Integration notes.

1. **Matching is a fixed rule,** with no AI: same machine and fault code first, then the same model with the same fault code, then the same alarm text, normalised. Each match shows why it matched.
2. **"Last time" panel** on a stop, alarm, ticket or machine page: up to 3 past fixes, each with what was done, parts used, time to fix, who fixed it, and a link to the original.
3. **Close with a fix:** when a maintenance ticket closes, ask 3 short fields (cause, what fixed it, parts) prefilled from the ticket. Skippable, but counted.
4. **Repeat-fault view** per line: faults that came back within 30 days, and whether the last fix held. This feeds 224's "repeat faults" KPI.
5. **AI may only explain:** it can summarise the matched fixes in plain words, citing each one, through `packages/ai` and tested with FakeLLM. It never ranks causes and never says a part is right.
6. **Tests first:** the match rules and their order, the panel's limits, the close-with-fix fields, the repeat rule. Browser specs for the panel on a ticket and a machine. An e2e scenario.

Done means: tests, tsc, your own specs (`--workers=1`, or let CI run them). Open a normal PR. Keep your report under 200 words.
