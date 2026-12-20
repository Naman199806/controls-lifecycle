# Exercise 3: add a tag mapping rule

**Task.** Plants name reject counters many ways: `RejectCount`, `Filler3.Rej_Cnt`, `REJECT_QTY`. Add one rule to
`workbook.py` so they map to `reject_count`. A *reject gate* tag such as `RejectGate_Open` is a bool, not a counter, and
must stay unmapped. Mind the order: the first matching rule wins.

**Why it matters.** The signal map names addresses to READ. A wrong role puts a gate flag into the quality rate.
Roles are a closed list; there is no role that writes.

**Real code to read first:** `services/collector/src/collector/mapping/signal_map.py` (`ROLES`, `FIELDS`: unknown keys are refused)
and `docs/integrations/opcua.md`.

**Check.** `make first-week N=3`. **Known answer.** `solution.py`.
