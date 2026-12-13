# 189 Try it on your own stop log in 15 minutes

Why (goal: 5 letters of intent): a plant manager should see their own minutes lost before any sales call. Today the demo shows sample data only, and a real tenant needs an account and setup.

Own: `app/try/**`, a new `features/try/**`, the landing "Try it" button target (`apps/landing/index.html` CTA only), browser specs under your own names. Parsing reuses the existing stop-log table import (brief 171) on the web side; no new API routes unless one already exists for previews (integration note otherwise).

1. `/try`: two choices: "Explore with sample data" (the current demo) and "Use my stop log" (upload one CSV or Excel file).
2. My stop log: the existing column-mapping preview, then a one-page result computed in the browser from that file only: minutes lost per day, the biggest repeat loss, MTTR, the baseline window, and every row skipped and why. Clearly labelled "Your file, not saved".
3. Nothing is uploaded or stored without an account: the file stays in the browser (say so on the page). "Keep this and invite my team" leads to sign-up with the file ready to import.
4. A "Reset demo" button on the sample path; "Sample data" vs "Your data" label visible everywhere on these pages.
5. Tests first: a synthetic CSV (your own fixture) through to the one-page result; a spec that no network request carries the file.

Done means: web tests, tsc, lint, your specs pass, one file at a time with `--workers=1`. Normal PR. Report under 200 words.
