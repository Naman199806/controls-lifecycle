---
type: object
cluster: work
universe: live
status: verified
verified: 2026-12-26 @ 1c42f254
description: How a question finds its page, by words (fixed rules) and, with a provider, by meaning.
entity: packages/ai/src/ai/features/troubleshoot/search.py
---

# Manual search

The search over one machine's manuals, line main notes and past work orders; a manual passage is the row (`manual_passage`) that holds a few lines and their embedding.

## Why this shape

It has to work with AI off, so words come first: stems, accents and a reviewed list of plant words. A weak match is never an answer; its page is shown apart as "might be this page". A fault code or catalog number matches exactly or not at all. A manual's words are worked out once, when it is read, so a big manual stays fast.

## Shape

- `search.py` (rules and ranking), `plant_words.py` (needs a plant-floor review), `tools.py` (the three lists).
- `manual_passage` (`db/migrations/0355_manual_passage.sql:10`), written by `worker/jobs_passages.py`, read by `api/passage_search.py`.
- `manual_words` (`db/migrations/0356_manual_words.sql`): each page's lines and words, one row per manual, written by the two reading jobs and by `worker.index_manual_words` for older ones. A row of another `WORDS_VERSION` is ignored.
- `found` on the troubleshoot answer is what a person sees with or without a model; `might_be` is filled only when nothing answers.
- Measured by `search_evals.py`; results in [search](../../../docs/evals/search.md).

Citations: `packages/ai/src/ai/features/troubleshoot/search.py:30`; `db/migrations/0355_manual_passage.sql:10`; `packages/store/src/store/manual_passages.py:42`; `packages/ai/src/ai/core/embed.py:47`

## Connected to

- **owned-by:** [machine](../plant-model/machine.md)
- **joins:** [work-order](../work/work-order.md), [fix](../work/fix.md), [line](../plant-model/line.md)
- **looks-like-but-is-not:** the screen's global search box (`routes/search_index.py`), which matches names and codes in the browser

## If you change this

- **Hits:** troubleshoot answers, the line assistant's machine tool, the chat bot, the question sets. Changing how a line becomes words changes `WORDS_VERSION`, and every manual is worked through again.
- **Does not hit:** fault-code lookup, `rules` verdicts, KPI values.

## Surfaces

| Surface | Role |
|---|---|
| Machine Troubleshoot tab | reads |
| Line assistant, chat bot | reads |

## See

- Source: [packages/ai/src/ai/features/troubleshoot/search.py](../../../packages/ai/src/ai/features/troubleshoot/search.py)
