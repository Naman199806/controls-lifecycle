# Exercise 1: add a stop reason

**Task.** The line has a new stop the operators call *Changeover*. Add it to `workbook.py` with code `S05`, in the
`planned` group, marked planned.

**Why it matters.** A stop is a `downtime_event`; planned stops are not unplanned loss, so the reason decides which
availability number a manager sees. A wrong flag moves a KPI.

**Real code to read first** (do not edit it today): `services/plantsim/src/plantsim/line.py` (`STOP_KINDS`, `REASON_TEXT`),
and the stop-reason copy in `packages/store/src/store/bulk.py`.

**Check.** `make first-week N=1`. Four tests; all green means done.
**Known answer.** `solution.py` in this folder (look only after you tried).
