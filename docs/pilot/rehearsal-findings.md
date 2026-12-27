# What the rehearsal found

The [rehearsal](../../tests/rehearsal/journey.py) runs the pilot's steps against a **simulated** plant of 14 machines. It
proves the software and the steps, not a real plant.

## Fixed

| What was wrong | Step it stopped or spoiled |
|---|---|
| A Sparkplug node heard after the collector connected was never listed, so there was nothing to map | Connect |
| Time before a machine's first reading was counted | Numbers |
| A connected line's state did not reach the map | Line map, fix from the map |
| A source behind its own clock was credited with the time in between | Numbers |
| A source that could not be read was not shown as a gap until it came back, and was counted for a few seconds past its last value | Numbers |
| Operators and technicians could not send a handover or save a fix, though the server lets them | Fix from the map, handover |
| Members were listed as "Member 01a2b3c4" instead of by name | A person leaves |
| The collector logged every message of one of its libraries | Install |

## Open

| Severity | What | Where | Step |
|---|---|---|---|
| High | The handover, the weekly review and the cockpit do not say that a stretch was not read, so a short number looks complete. The line's KPI page does say it | `services/api/src/api/routes/handover.py`, `weekly_review.py`, `cockpit.py` | Handover, weekly review |
| Medium | A misspelt machine name with no word in common ("Filer" for "Filler") is attached to the line only, counted as "matched", and nobody is asked | `packages/store/src/store/known_names.py`, `packages/parser/src/parser/mes/matching.py` | Import the stop log |
| Medium | A Sparkplug node that announced itself before the collector connected lists nothing until it announces itself again. The collector only reads, so it cannot ask | `services/collector/src/collector/sources/mqtt.py` | Connect |
| Medium | "Downtime" is machine minutes added up on the KPI page and handover, and time with any machine stopped on the weekly review (now said on that page) | `packages/rules/src/rules/shift.py` | Weekly review |
| Medium | A source whose clock is behind is not flagged on screen: its stops are shown at its own time, early by the difference. A warning was tried and removed, because a delayed upload looks the same | `packages/rules/src/rules/data_quality.py` | Numbers |
| Medium | When the collector's buffer is full it drops the oldest values without recording a gap (read in the code, not exercised) | `services/collector/src/collector/mapping/buffer.py` | A long outage |
| Low | The KPI page says its numbers come "from the line's MES exports" when they are live | `apps/web/features/kpis` | Numbers |
| Low | A warning about the stop log's coverage appears over live numbers | `apps/web/features/kpis` | Numbers |
| Low | A stop log headed "Start, End" is not recognised; the person has to choose what it is | `apps/web/features/add-files/detect.ts` | Add your files |
| Low | One rebuild reads at most 100,000 raw values (read in the code, not exercised) | `packages/store/src/store/connections.py` | Numbers |

## Clicks and time by role

From one full run (commit e4beb3e3, a GitHub Linux runner). Each run keeps its own table, step by step, in its
`rehearsal` artifact. Seconds include waiting for the plant.

| Role | Steps | Clicks | Screens | Seconds |
|---|---|---|---|---|
| Admin | 22 | 52 | 15 | 36.8 |
| Controls engineer | 11 | 128 | 8 | 107.5 (about 90 waiting for the sources) |
| Operator | 4 | 9 | 3 | 270.4 (almost all waiting for a machine to stop) |
| Technician | 4 | 5 | 4 | 7.6 |
| IT | 2 | 3 | 1 | 1.8 |

For comparison, [first day](first-day.md): brief 325 counted 77 admin clicks, and 329 left the admin at 88 clicks,
8 screens opened by address and 40.3 s, the operator at 10 clicks, 4 screens and 7.7 s. The journeys differ: the
rehearsal imports fewer kinds of file and connects the line live. Most of the controls engineer's clicks are approving
the map, signal by signal (47 for the largest source).
