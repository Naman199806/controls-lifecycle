# 284 Live numbers you can act on

Why: with direct data, the KPIs should update within seconds and say what to do now. They should not be a report of yesterday.

Own: `packages/rules` live KPI formulas, `apps/web/features/live/**`, `features/floor/**`, and `features/alerts/**`.

1. **Live OEE per machine and line** (availability, performance, quality) for the running shift. It is updated every 10 seconds from 283's states and counts, with the same formulas and explain panel (262) as the daily numbers. Rules tests prove live equals end-of-shift once the shift closes.
2. **Act now:** when a machine has been stopped longer than its usual fix time for that fault, or the line is behind plan by more than a set amount, show the owner a single card. It says what's stopped, the last fix that worked (242 fault knowledge), who's on shift, and an Open-a-ticket button. Fixed thresholds per line, which the owner can edit.
3. **Line screen and phone:** both show the same live numbers. Phone push for the owner is opt-in and respects quiet hours (258).
4. **Accuracy check:** a daily reconciliation of live counts against the PLC's own shift counter, if one is mapped. A difference over 1% raises a data-health item.

Hard rule from CLAUDE.md: read-only toward plant systems, always. No code path may write a tag, download a program, change a mode or acknowledge an alarm; a test proves each driver has no write call. Synthetic data and simulators only. Done means: your own unit tests, tsc and lint where web is touched, and simulator tests in CI. Normal PR, report under 200 words.
