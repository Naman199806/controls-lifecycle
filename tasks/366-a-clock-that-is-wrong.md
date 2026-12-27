# 366 A clock that is wrong

The most serious open finding of the rehearsal: a source whose clock is behind is not flagged. Its stops are shown early by the difference, so the wrong machine looks like the cause of a line stop. A warning was tried and removed, because a delayed upload looks the same (`docs/pilot/rehearsal-findings.md`).

1. Tell the two apart at the source: the collector knows when it received a value and what time the value carries. For a live subscription the difference is the clock; for a catch-up or a history read it is not. Send that difference per source, with how it was measured. No raw value changes.
2. A fixed rule with its numbers written down says "behind by about 7 minutes", "ahead", "jumping" (drift, a daylight saving hour, a time zone set wrong) or "cannot tell". An older collector: "cannot tell", never "fine".
3. The warning stands on data health, the connect page and the machine's card, in plain words with what to do at the plant. Racklore never sets a clock.
4. On the line, the constraint and the cause of a stop: when two machines' order in time depends on clocks that differ by more than the gap between them, say the order is not certain instead of naming a cause.
5. A person may accept a correction for a source from a date: shown on every number it touches, in the audit log, undone in one step. Stored values keep their own time. Signed handovers and published reports keep their numbers.
6. The collector PC's own clock: `collector doctor` and the fleet page already measure it. Use one wording for both.
7. The rehearsal gets a source that is 7 minutes behind, one an hour off and one that uploads late with a right clock. The first two are flagged, the third is not. Move the finding to Fixed.

Owns: the clock measurement in the collector, the rule, data health's warning and the correction. Not the approval screen (365), not disk and restarts (367). Migration number 0366.

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures, English and Spanish, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
