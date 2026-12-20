# 290 Alerts people trust

Why: live data makes alerts possible on every tag. Too many and people mute them. Each alert has to be worth a look, and reach the right person.

Own: `packages/rules/src/rules/live_alerts/**`, `apps/web/features/alerts/**` and `services/api/src/api/routes/live_alerts.py`.

1. **Rules, not guesses:** a line stopped longer than its usual (p90 of the last 4 weeks for that stop reason), OEE below the shift target for 30 min, a repeat fault 3 times in a shift, a tag gone quiet. Each rule cites where its threshold comes from.
2. **Routing** by department and shift (the people tree): maintenance gets faults, production gets rate, quality gets rejects. Never to someone off shift.
3. **Quiet by design:** one alert per cause per hour, grouped, with snooze and 'not useful' (feeds 240's alert-quality numbers). A weekly line shows alerts per person and how many were acted on.
4. **Channels:** in-app and phone push via 204's notifications; email digest only.
5. **Test:** rule unit tests with synthetic streams (including a noisy tag that must not page), and an e2e scenario (stop, then alert, then ack, then resolved).

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Every new page needs its route, access-matrix row and a link from somewhere (the 270 reachability check enforces it). Synthetic data only, labelled as sample. Normal PR, report under 200 words.
