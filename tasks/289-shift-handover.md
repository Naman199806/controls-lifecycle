# 289 Shift handover that writes itself

Why: with live data (280-284) Racklore knows what happened on a shift. Handover is still a paper note or a shout across the floor. Make it a 2-minute read built from the data.

Own: `apps/web/features/handover/**`, `services/api/src/api/routes/handover.py` and `packages/store/src/store/handover.py` (+ one migration).

1. **Draft at shift end:** built from live numbers, stops, HMI alarms, open work orders and fixes captured during the shift. Every line links to its source. The rules pick what goes in (top 3 losses, anything still down, safety-tagged alarms first); AI may only reword the summary, and it is labelled.
2. **Outgoing lead edits and signs;** the incoming lead acknowledges. Unacknowledged after 30 min shows on the line page.
3. **Phone first at 390:** readable in 2 minutes, works on a slow connection, voice note attachable (reuse capture).
4. **History:** a handover list per line, searchable, kept with the weekly review.
5. **Test:** store tests on the selection rules, an API test, and an e2e scenario (shift ends, draft, sign, acknowledge).

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Every new page needs its route, access-matrix row and a link from somewhere (the 270 reachability check enforces it). Synthetic data only, labelled as sample. Normal PR, report under 200 words.
