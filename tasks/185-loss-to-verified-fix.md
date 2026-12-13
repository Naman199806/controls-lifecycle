# 185 From the biggest loss to a fix that is proven to work

Why: the line shows its biggest loss, and techs log fixes, but nobody sees whether the fix worked. Closing that loop is the whole product: loss → cause → action → result.

Own: the line Overview's "biggest loss" card and the machine performance page (`features/lines/line-overview*`, `features/machines/**` performance view), a new `features/fix-check/**`, browser specs under your own names.

1. From the biggest loss: one button "Act on this" that opens a short form: likely cause (from past fixes, cited), what will be done, owner, due date. It creates a work order (brief 179's create flow) or a project, linked to the fault.
2. After the action is marked done, Racklore watches that fault on that machine: stops, minutes and MTTR in the same number of days before and after, from the stop log (a fixed rule, unit-tested, in `packages/rules` if a Python rule is needed; otherwise a pure TS function with tests).
3. Result states in plain words: "Working: 0 repeats in 14 days (was 5)", "Too early: 3 of 14 days", "Not working: 4 repeats in 14 days (was 5)". Nothing claims a cause; only counts.
4. A "Fixes this month" list on the line page: action, owner, state, minutes saved so far.
5. Tests first: rule tests for the before/after window and states; a browser spec from biggest loss to "Too early".

Done means: web tests, tsc, lint, `pytest packages/rules` if you touched it, your specs and line-hub specs pass, one file at a time with `--workers=1`. Normal PR. Report under 200 words.
