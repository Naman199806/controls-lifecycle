# 215 Case study builder: prove what a pilot recovered

Why: the Q1 goal includes one real case study. When a pilot plant fixes a loss, we need a factual, approved before/after story built from its own data, never a claim we made up.

Own: `features/case-studies/**` (extend), `app/settings/case-studies/**`, API routes, browser specs under your own names.

1. **Build from evidence:** pick a verified fix (185) or project (201); the builder pulls the before and after windows (same shift pattern, same product where possible), minutes recovered, OEE change, cost per minute if the plant set it, and the tickets and line book changes involved.
2. **Honest maths:** show the comparison windows, the data trust level (214) and reason coverage (211); refuse to build when either window has under 5 shifts of trusted data; never extrapolate beyond what was measured ("over 6 weeks", not "per year" unless 12 months exist).
3. **Plant approval:** a draft is private; the plant's named approver must approve the exact text and numbers before it can be exported; the plant can anonymise its name; no logos unless the plant uploads and approves them.
4. **Export:** one-page PDF and a web page for our site, both showing "Approved by <plant role> on <date>".
5. Tests first: unit tests for window selection and the refusal rules; browser specs for build, approve, anonymise, export.

Done means: web tests, tsc, touched Python tests, your specs (one file at a time, `--workers=1`, or CI). Normal PR. Report under 200 words.
