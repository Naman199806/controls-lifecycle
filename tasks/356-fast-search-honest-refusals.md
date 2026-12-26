# 356 Fast search in big manuals, and the English pages 355 lost

355 measured itself honestly. Two things are left.

1. The first question on a 1000-page manual takes 4.7 s (1.0 s before 355), because every passage is worked out again per request. Work the words out once, when the manual is read, and store them with the passage (`manual_passage`, migration 0355). Old manuals: done in the background by the worker, searched the old way until then. Target: under 0.5 s for the first question on 1000 pages, measured and in the PR.
2. On the held-out set, Spanish went from 2/14 to 9/14, but English fell from 11/14 to 9/14, because weak matches are now refused. Show a weak match as "might be this page" with the page's own words, clearly apart from an answer, never as the answer. Fault codes and catalog numbers stay exact: a near code is never offered, not even as "might be".

Write a new held-out set of 40 questions (20 English, 20 Spanish, 12 with no answer) before changing anything, and score it once. Report right in the first 3, wrong given as an answer, and refusals. Wrong answers may not go up from 355.

Owns: the search in `packages/ai` (355), the passage store and job, the troubleshoot screen's found list, tests. Not the answer guards (354).

Done means: tests first, no provider called, synthetic manuals labelled as sample, RLS on anything new, no key-shaped literals, update the matching `map/` card and `CONTEXT.md`. Normal PR; read CI with gh, fix and push until green. Report under 200 words.
