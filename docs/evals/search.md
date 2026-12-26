# Search in a person's own words (brief 355)

Code: `packages/ai/src/ai/features/troubleshoot/search.py` (rules), `plant_words.py` (the word list), `search_evals.py`
(the measure). Tests: `packages/ai/tests/test_search.py`, `tests/e2e/test_zz_search_words.py`.

```
python -m ai.features.troubleshoot.search_evals [--set main|field|held-out] [--misses]
```

All manuals, notes, work orders and questions are made-up SAMPLE data (`search_corpus.py`).

## The three question sets

| Set | Questions | How much to trust it |
|---|---|---|
| `main` | 72 (en, es; 20 with no answer) | Written first, before any change, but by the author of the word list. Flatters the search. |
| `field` | 40 | Written by someone who saw only the sample files. Its misses were read while tuning. |
| `held-out` | 40 | Written by someone who saw only the sample files, scored once after the code was final. **Use this one.** |

## Before and after, search by words (no AI)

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

| | Before | After |
|---|---|---|
| Sample files, per question | about 1 ms | about 1 ms |
| 100 pages of 40 lines, first question of a request | 0.1 s | 0.45 s (then 10 ms) |
| 1000 pages, first question of a request | 1.0 s | 4.7 s (then 0.1 s) |
| Words, cost per 1000 pages | 0 | 0 |

## By meaning (step 2)

**Not measured: no embedding provider is wired in, and the fake one only proves the plumbing.** Until a service calls
`ai.core.embed.set_embedder_factory`, search is by words. Cost when a provider is chosen: one passage per three lines
with the line on each side, so about one page's text per page. At an assumed 700 tokens a page that is about 700,000
tokens per 1000 pages, once, plus a few tokens a question; at an assumed 0.02 USD per million tokens, under 0.02 USD.
Check both assumptions against the chosen provider, and measure quality with the three sets before turning it on.
The `min_similarity` below which a passage is not a match belongs to the model and has to be set from that measurement.
