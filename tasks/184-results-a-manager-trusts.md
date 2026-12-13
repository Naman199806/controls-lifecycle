# 184 Results a plant manager trusts in two minutes

Why (goal: 5 letters of intent, 1 case study): Results is the page that turns a pilot into a purchase. Today it is a long list of criteria and numbers. A plant manager needs the answer, the picture, and every check that could make it unfair, on one screen, and a PDF for their boss.

Own: the Results page (`/settings/plan` pilot results and `features/plans/plan-view.tsx` results part, `features/impact/**` views), the Results PDF, browser specs under your own names. Not the sidebar or Home (brief 183).

1. Lead with the answer in one sentence: "Filler line 1 lost 191 fewer minutes in the pilot than in the 30 days before (29% less)", from `impact-1` only.
2. One chart: downtime minutes per day, baseline window and pilot window side by side, the pilot start marked. One line each for MTTR and stops below it.
3. "Is this fair?" box: every check from the impact rule (stops per window, window lengths, run hours or volume, stops with no end) with pass or warning in plain words; nothing hidden behind a click.
4. Drill down: click a day or a number to see the stops behind it (machine, reason, minutes), each linking to the stop.
5. Criteria list stays, below, each with its evidence and who confirmed it.
6. PDF: the same one page (answer, chart, fairness box, criteria), with the plant's name, dates and "Sample data" when it is.
7. Tests first: a spec for the answer sentence, the fairness box, drill-down to stops, and the PDF download.

Done means: web tests, tsc, lint, your specs and the plans/pilot specs pass, one file at a time with `--workers=1`. Normal PR. Report under 200 words.
