# 278 Pilot proof and case study

Why: Q1 needs 1 case study and 5 LOIs. The pilot must produce an honest, verified before-and-after that a plant manager will sign off.

Own: `apps/web/features/impact/**`, `features/pilot/**`, `packages/rules` impact formulas, `packages/reports` templates.

1. **Pilot scorecard:** the baseline window locked before go-live; weekly downtime minutes recovered per line with the 262 explanation; confounders flagged (volume changes, line down for other reasons); and a confidence statement in plain words. Fixed rules only.
2. **Sign-off flow:** the plant manager reviews the numbers, comments, and approves or disputes each line. Approved numbers lock with their audit trail.
3. **Case-study draft:** a one-click PDF and doc built from approved numbers only, with blanks for quotes the customer writes themselves. No invented quotes or logos. A customer-name toggle defaults to anonymous.
4. **LOI pack:** a printable one-pager with the pilot scope, success criteria (from the scorecard) and the next step, plus a template letter of intent with the commercial terms left blank.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Synthetic data only: no customer files, no real company names or logos. Normal PR, report under 200 words.
