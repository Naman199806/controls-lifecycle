# 359 Nothing forgotten at shift change

A temporary repair that the next shift takes for a real one, and an issue that has been passed on for a week without anyone noticing, are how the same machine stops twice. The handover shows neither.

1. When a fix is saved (fix card, ticket, incident, handover): "Is this a lasting fix or temporary?". One tap, not required. Not answered shows as "not said", never as fixed.
2. A temporary repair stays on every handover, on the machine's card and on the line's open list until a person says what lasting fix replaced it, or that it is accepted as it is, with a name and a reason.
3. Every open item on the handover says how long it has been carried: "open for 4 shifts, since Tuesday night". Counted from the plant's own shift calendar by a fixed rule. No calendar: say days.
4. Top of the handover: at most three things for the first hour. Racklore suggests them by a rule it shows (safety first, then what stops the line, then what is due), the lead picks and names who. Never more than three.
5. Safety is always the first section and never blank: "none reported" is a choice a person makes.
6. The weekly review lists temporary repairs older than a week and items carried more than five shifts. About machines, never a ranking of people or shifts.

Owns: the lasting/temporary answer and its store, the handover's sections and carried count. Migration 0363 (0360 and 0361 are taken; it must come after them). Starts after 358 (both change the handover). Not how downtime is counted (357).

Done means: tests first, an e2e over several shifts, tenants stay apart, works offline as the fix card does, 390, 768 and 1440 pictures, English and Spanish, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
