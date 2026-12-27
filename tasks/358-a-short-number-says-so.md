# 358 A short number says so

Starts after 345 is merged. The rehearsal (`docs/pilot/rehearsal-findings.md`) found places where Racklore knows a stretch was not read, or loses one, and does not say it. In a pilot that is worse than a missing number: it looks complete.

1. The handover, the weekly review and the cockpit say when part of their window was not read: how long, which machines, and that the numbers are from the rest. One shared read and one component, the same words as the KPI page. The signed handover and the published review keep that line. Nothing missing: nothing is shown.
2. The collector's buffer: when it is full it drops the oldest values without a trace. Record the dropped stretch as a gap that reaches the server, also after a restart, and test it by really filling a buffer. Report how many hours the default buffer holds for 14 and 60 machines.
3. A machine name in an import that matches nothing with certainty is a question for a person, never "matched" to the line. Offer the closest names. Rows wait until it is answered and the count says so.
4. A Sparkplug node that announced itself before the collector connected: say on the connect page that it is waiting for the node to announce itself again and what to do at the plant. The collector stays read-only; it never asks the node.
5. One rebuild reads at most 100,000 raw values: prove what happens above that. If anything is left out, read in pages.
6. Add each fixed case to `tests/rehearsal`, and move its line from Open to Fixed in the findings.

Owns: the not-read line on the pages in 1, the collector's buffer and its gap, the import's name matching, the connect page's waiting text. Not how downtime is counted or which source is used (357), not `features/line-3d` (342).

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures, English and Spanish, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Migration 0358 if one is needed. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
