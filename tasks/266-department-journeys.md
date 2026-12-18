# 266 A journey per department

Why: unit tests pass while the real path a person takes breaks between modules. Each of the 8 departments needs its top tasks covered end to end.

Own: `tests/browser/specs/journeys/*.journey.spec.ts` (new ones; extend existing ones in place), plus bug fixes they uncover.

1. **One journey per department** (`docs/departments.md`), three top tasks each, crossing modules. For example, Maintenance: an alert becomes a ticket, then a work order, then a captured fix shows in fault history. Quality: a hold becomes a ticket, then a controlled line-book change is proposed and approved. Controls: a PLC change, What changed, and an engineering change. Run each at 1440 and 390, mock mode.
2. **Use only what a person sees:** roles and labels, no test ids unless there's no accessible name. Each step asserts the visible result.
3. **Fix the bugs found**, at their root, with a unit test each.
4. **Stack mode:** the two most important journeys also run against the real API in `tests/stack`.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Fix bugs at their root in the module that owns them; list anything outside your files under Integration notes. Normal PR, report under 200 words.
