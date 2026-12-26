# Search in a person's own words (briefs 355, 356)

Code: `packages/ai/src/ai/features/troubleshoot/search.py` (rules), `plant_words.py` (the word list), `search_evals.py`
(the measure). Tests: `packages/ai/tests/test_search.py`, `tests/e2e/test_zz_search_words.py`.

```
python -m ai.features.troubleshoot.search_evals [--set main|field|held-out|held-out-356] [--misses]
```

All manuals, notes, work orders and questions are made-up SAMPLE data (`search_corpus.py`).

## The question sets

| Set | Questions | How much to trust it |
|---|---|---|
| `main` | 72 (en, es; 20 with no answer) | Written first, before any change, but by the author of the word list. Flatters the search. |
| `field` | 40 | Written by someone who saw only the sample files. Its misses were read while tuning. |
| `held-out` | 40 | Written by someone who saw only the sample files, scored once for 355. Read since, so no longer held out. |
| `held-out-356` | 40 | Written before any 356 change by someone who saw only the sample files, scored once. **Use this one.** |

## Brief 356: a weak match is offered apart

When nothing on file answers, up to two manual pages that share some of the question are shown as "might be this page",
in their own words. It is never counted as an answer, and never offered for a question that names a fault code or part
number. What counts as an answer did not change.

| `held-out-356`, scored once | 355 code | 356 code |
|---|---|---|
| Right in first 3 | 18/28 (English 9/14, Spanish 9/14) | 18/28 (English 9/14, Spanish 9/14) |
| Wrong answers given | 4 | 4 |
| Correctly refused | 9/12 | 9/12 |
| Missed, but the right page shown as "might be" | none offered | 6 of 10 |
| "Might be" shown where nothing is on file | none offered | 0 of 12 |

The 0 of 12 is this set's luck as much as the rule's: on `held-out` (used to set the floor, so it flatters nothing)
a page is offered on 5 of 12 questions that have no answer.

## Before and after brief 355, search by words (no AI)

A question is right when a source that answers it is in the first 3 results of its own list (manuals, line main, work
orders). A wrong answer is anything shown for a question nothing answers, or only wrong sources for one that has an answer.

| Set | Right in first 3: before -> after | Wrong answers given | Correctly refused |
|---|---|---|---|
| held-out | 13/28 -> 18/28 (English 11/14 -> 9/14, Spanish 2/14 -> 9/14) | 11 -> 5 | 5/12 -> 10/12 |
| field | 15/28 -> 25/28 | 8 -> 4 | 5/12 -> 9/12 |
| main | 28/52 -> 51/52 | 7 -> 0 | 17/20 -> 20/20 |

English recall on held-out went down: the old search showed anything sharing one word, which found more English
answers and also answered most questions that had none.

## Time and cost

First question on 1000 pages (two 500-page SAMPLE manuals, the reader's limit, 40 lines a page), one Windows PC, a
local Postgres, the same script before and after:

| | 355 | 356 |
|---|---|---|
| Whole troubleshoot request, median of 7 | 12.3 s (10.4 to 14.0) | 0.42 s (0.33 to 0.53) |
| Search alone, pages already in memory | 3.9 to 4.5 s | about 0.4 s |

355 opened the PDF and worked every line out on every request. Now that happens once, when the manual is read
(`manual_words`, migration 0356), and takes about 7 s for 500 pages in the worker. A request right after the API
starts also pays one-off imports, about 0.5 s. A manual read before 356, or after the word rules change, is searched
the old way until the worker's job (`worker.index_manual_words`, every 2 minutes) has done it.

Words cost nothing per 1000 pages beyond storage, about 6 MB of text in the database for this sample.

## By meaning (step 2)

**Not measured: no embedding provider is wired in, and the fake one only proves the plumbing.** Until a service calls
`ai.core.embed.set_embedder_factory`, search is by words. Cost when a provider is chosen: one passage per three lines
with the line on each side, so about one page's text per page. At an assumed 700 tokens a page that is about 700,000
tokens per 1000 pages, once, plus a few tokens a question; at an assumed 0.02 USD per million tokens, under 0.02 USD.
Check both assumptions against the chosen provider, and measure quality with the three sets before turning it on.
The `min_similarity` below which a passage is not a match belongs to the model and has to be set from that measurement.
