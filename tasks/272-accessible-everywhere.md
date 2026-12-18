# 272 Accessible everywhere

Why: plants have people on gloves, phones, screen readers and keyboards. Every page must work for them.

Own: `tests/browser/specs/a11y-*.spec.ts` and `audit/a11y.ts`, plus fixes in the pages flagged.

1. **axe:** zero serious or critical findings on every route in the access matrix, at 390 and 1440, light and sunlight themes. Fix each at its root, in shared components where possible.
2. **Keyboard-only journeys:** the top task of each department done with the keyboard alone. Focus stays visible, there are no traps, and dialogs return focus.
3. **Screen reader names:** every icon button has a name, every chart has a text summary (249 kit), and every table has a caption.
4. **Gate:** CI fails on any new serious finding.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Fix bugs at their root in the module that owns them; list anything outside your files under Integration notes. Normal PR, report under 200 words.
