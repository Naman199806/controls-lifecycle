# 240 Alerts people trust

Why: alerts (features/alerts, alerts-mobile, 204 notifications) fire on every rule hit. A line with a chattering sensor buries the owner, and there's no acknowledge or escalate step. When people mute alerts, Racklore loses its hold on the floor. Use the alarm management ideas of ISA-18.2 (rate per operator, chattering, standing alarms), applied to Racklore's own alerts. Read-only toward plant alarms: this is about our notifications.

Own: `features/alerts/**`, `features/alerts-mobile/**`, `packages/rules/src/rules/alert_quality.py`, `services/api/src/api/routes/alerts*.py`, store module `alerts.py` (extend), migration `0240_alert_quality.sql`, and specs under your own names. 204 owns delivery channels: extend through its API.

1. **Dedupe and group:** the same rule on the same line or machine within a window becomes one alert with a count. Detect chattering (fires more than N times an hour) and flag it.
2. **Acknowledge and escalate:**
   - each alert has states open → acknowledged → resolved;
   - an unacknowledged alert past its time escalates to the owner's manager (223), at most once;
   - acknowledging from the phone takes 1 tap.
3. **Per-line settings:** thresholds, quiet hours by shift, and mute for a set time with a reason (audited). A muted rule shows as muted, never silently gone.
4. **Alert health page** per line and plant: alerts per person per hour, top 10 noisiest rules, chattering rules, standing (open over 24 h). Each one has a "tune this rule" link.
5. **Every alert says why:** the rule, the number that tripped it, the threshold, and a link to the source page.
6. **Tests first:** dedupe windows, the chattering rule, the escalation timing and once-only, quiet hours across midnight, mute audit. Browser specs for ack, mute and the health page. An e2e scenario.

Done means: tests, tsc, your own specs (`--workers=1`, or let CI run them). Open a normal PR. Keep your report under 200 words.
