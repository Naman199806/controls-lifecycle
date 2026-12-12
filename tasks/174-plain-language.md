# 174 Every number explains itself

Why: managers and techs read "OEE 61%", "MTTR 34.8 min", "availability" and "repeat stops" without knowing how they were worked out or whether 61 is good. A number nobody understands does not get acted on.

Own: a new `components/ui/explain.tsx` (term tooltip and "what this means" popover), `lib/glossary.ts`, the KPI cards and tables that show these terms (find them under `features/**`), `docs/voice.md` only as reference.

1. Glossary of every KPI and term the app shows (OEE, availability, performance, quality, MTTR, MTBF, downtime minutes recovered, repeat stop, planned stop, baseline, pilot window, coverage warning, near miss): one plain sentence, how it is calculated in words, and the source rule (`rules.kpi`, `rules.impact`).
2. Every KPI card gets: the term with a dotted underline that opens its explanation; the window it covers ("last 7 days", "2 Nov to 1 Dec"); and a one-line "what to do" when the number is worse than its baseline (from data already shown, never invented targets).
3. Terminology pass: one name per thing across the app (stop vs downtime event vs failure; work order vs job). Make a table of renames in the PR.
4. Keyboard and screen readers: the explanation opens on focus and reads out.
5. Tests first: unit test that every glossary key is used and every term shown on the KPI pages has a glossary entry; one browser spec opening two explanations.

Done means: web tests, tsc, lint and the specs for pages you touched pass (`--workers=1`). Normal PR. Report under 200 words.
