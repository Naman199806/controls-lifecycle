# HMI alarm history (brief 282)

Read-only. The collector reads what the HMI already logged: alarm raised, acknowledged, cleared, with the alarm text.
It never acknowledges, shelves or changes an alarm, writes a tag or changes a mode (`services/collector/tests/alarms/test_alarm_no_writes.py`).

| Source | How | Notes |
|---|---|---|
| OPC UA Alarms & Conditions | event subscription on a read-only session | emits only on a state change; refuses a session that could write |
| Ignition alarm journal | one allow-listed SELECT on a view of `alarm_events` | `eventtype` 0 active, 1 clear, 2 acknowledged; `eventid` ties them |
| FactoryTalk Alarms and Events | allow-listed SELECT on the A&E history database, read-only login | Condition text: Active / Acknowledged / Return to Normal |
| WinCC / TIA alarm logging | allow-listed SELECT, or CSV archive | State 1 came in, 2 went out, 4 acknowledged |
| Generic CSV | column mapping (`AlarmSpec`) | event rows (one per event) or occurrence rows (Time In / Ack / Out) |

Plant IT writes the SELECT (it takes one parameter, `:since`) and returns the column names the preset expects, or maps
them with `AlarmSpec`. Rows with an unknown state or no time are skipped and counted, never guessed. Confirm the state
values against your site's export before go-live: sites differ.

## How a stop gets a reason
1. The first-out alarm is the earliest alarm raised from 120 s before the stop to 10 s after it.
2. Its text is shown with a suggested reason, only if people confirmed that text -> reason pair at least twice and it holds
   at least 60% of that text's confirmations. Numbers are masked, so "Jam at PE12" learns from "Jam at PE13".
3. A person confirms, changes or dismisses it. Confirmed and changed pairs train the map. No model is involved.

## KPIs (ISA-18.2 / IEC 62682, EEMUA 191)
Alarm rate per hour and per 10 minutes (up to 1 acceptable, up to 2 manageable, above 2 over capacity), flood (more than 10
activations in 10 minutes, ends at 5 or fewer), standing (active more than 24 h), chattering (3 or more activations of one
alarm within 1 minute), and the alarms that fire most. Thresholds are the defaults in `store.alarm_rules`.
