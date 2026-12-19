# Incident 04: stop reasons look wrong

Game-day scenario: `wrong_stop_reasons`

## Symptom
The plant says the downtime reasons are wrong: the loss tree does not match what happened, or most minutes have no reason.

## Detect
- A plant complaint (this one has no automatic alarm: a wrong reason is a judgement of the plant).
- `GET /lines/{id}/stop-reasons/coverage` shows a low share of downtime minutes with a reason.

## Checks
1. Is the reason **missing** (coverage low) or **wrong** (a reason given that the plant disagrees with)? They have different fixes.
2. Where did the reason come from: an operator at the machine, a fault map, or a suggestion someone confirmed? `GET /stops/{id}/reasons` lists every reason ever given, newest first. The original stop is never changed.
3. Is the fault map for the machine current (fault code to reason)? A PLC change can renumber codes.
4. Is the loss tree the plant's own? Reasons come from it; a default tree will not match their words.

## Fixes
1. Wrong reason: an operator or lead gives the right one (appended; history stays). Use split or merge for stops that were cut wrongly.
2. Missing reasons: ask the shift lead to clear the open queue (`/lines/{id}/stop-reasons/queue`); suggestions come from fixed rules and are only confirmed by a person.
3. Stale fault map: update the map from the current program and re-check the next stops.
4. Tell the plant plainly which of the three it was, and what changed.

## Escalate
Reasons differ between two screens for the same stop: a numbers-agree defect. Capture both request ids and open a bug.
