# Runbook: catalog bootstrap

Seeds lifecycle facts (status, successor) for common parts, so a new customer does not see
"Unknown" everywhere. **Nothing is written to the catalog by this tool.** Every result becomes a
proposal in the review queue with the verbatim quote and the source URL; a person confirms or
rejects it in Review, and only a confirmed proposal reaches `lifecycle_record`.

## What it does, per part

1. Takes the next part from the seed lists (`data/catalog_seeds/*.csv`: vendor, catalog_number,
   family; public catalog numbers only), skipping parts that already have a lifecycle record and
   parts done in the checkpoint.
2. Builds candidate URLs from `data/catalog_seeds/sources.json` (vendor URL templates).
3. Fetches them politely: allowlisted vendor domains only (https), robots.txt honored for the
   worker's User-Agent `controls-lifecycle-worker`, one request per host every `--min-interval-s`
   seconds (or the site's longer `Crawl-delay`), and 200 pages are cached in the document store
   under the bootstrap tenant (`catalog-bootstrap/pages/…`, reused for 30 days).
4. Runs the worker job `refresh_lifecycle_into_review` in-process: the model proposes, the
   deterministic checks verify (verbatim quote on the page, catalog number near it, status word
   in the quote, successors present on the page). Verified and failed-but-named-status proposals
   go to the review queue; failed ones are shown as unverified and cannot be confirmed.
5. Logs each model call to `llm_call_log` (feature `lifecycle_research`, tokens, cost).
6. Appends the outcome to the checkpoint (`proposed`, `queued_unverified`, `nothing_found`,
   `no_sources`, or `failed`, which a resume retries).

## Before the first real batch

- **Check the URL templates by hand.** Open one template URL per vendor in a browser for a
  catalog number you know. The templates in `sources.json` are a starting point, and the
  Mitsubishi Electric one is a site search page. If a vendor only publishes lifecycle status on a
  page that needs a login, remove that vendor's template; parts then end as `no_sources`.
- **Read the vendor's terms of use** for automated access. robots.txt is necessary, not sufficient.
- **A tenant to receive the proposals.** Use an internal "Catalog curation" tenant and one of
  its members:
  `CATALOG_BOOTSTRAP_TENANT_ID=<uuid>` and `CATALOG_BOOTSTRAP_USER_ID=<uuid>`.
- **Price the model.** The spend cap is enforced from a price table. The default table only lists
  Claude models, so for OpenAI write a JSON file with the current prices from the provider's
  pricing page and point `AI_PRICE_TABLE` at it:

  ```json
  {"gpt-your-model": {"input": 0.0, "output": 0.0}}
  ```

  (USD per million tokens; fill in real numbers.) Without a price the tool refuses to spend.
- `.env` holds `AI_PROVIDER=openai`, `OPENAI_API_KEY`, `OPENAI_MODEL`, and `DATABASE_URL`.

## Run a capped batch

From the repo root, with the project venv:

```bash
# 1. Dry run (the default): plan, skips, cost estimate. No fetches, no model calls.
python -m scripts.catalog_bootstrap --vendor rockwell --limit 20

# 2. Real batch with a hard cap for the whole checkpointed batch.
python -m scripts.catalog_bootstrap --vendor rockwell --limit 20 --max-spend-usd 1 --yes-spend

# 3. Continue the same batch later (done parts are skipped, the cap counts earlier spend).
python -m scripts.catalog_bootstrap --vendor rockwell --limit 50 --max-spend-usd 3 --yes-spend --resume
```

Flags: `--vendor` (repeatable; `rockwell`, `siemens`, `mitsubishi` or full names; default all),
`--limit N` (0 = no limit), `--checkpoint PATH` (default `.data/catalog_bootstrap/checkpoint.jsonl`),
`--model` (price the estimate with another model), `--min-interval-s` (default 5),
`--database-url`, `--tenant-id`, `--user-id`.

Start small (`--limit 20`, `--max-spend-usd 1`) and review that batch before a bigger one.

### The spend cap

- Before each part, the run stops if that part's worst case (all pages at the full window,
  ~3 characters per token, a full 1024-token answer) no longer fits under the cap.
- Each model call is also refused if its own worst case would cross the cap.
- Actual cost comes from the token usage the provider reports. It is added to the checkpoint and
  to `llm_call_log`.
- The cap covers the whole checkpoint: `--resume` with the same cap spends nothing more. Raise
  `--max-spend-usd` to continue.

The output ends with `Spent $X this run, $Y of $CAP in this checkpoint` and, if the cap was hit,
`Stopped: the spend cap would be exceeded`.

## Review the results

1. Sign in as a member of the curation tenant and open **Review** (or `GET /review/pending`).
   Proposals from this tool have source kind `web_page` and target `lifecycle_record`.
2. For each one, open the source URL and check that the quote is on the page and is about this
   part. Confirm (`POST /review/{id}/confirm`) or reject with a reason
   (`POST /review/{id}/reject`). Unverified proposals cannot be confirmed; reject them or
   research by hand.
3. Spend check: `select sum(cost_usd), count(*) from llm_call_log where feature = 'lifecycle_research'
   and created_at > now() - interval '1 day';`
4. Batch summary: `checkpoint.jsonl` has one line per part with outcome, extraction id and cost.

## Measuring the extraction (eval)

`data/catalog_seeds/eval/lifecycle_eval.json` is a small synthetic labelled set (fake pages).

```bash
python -m scripts.catalog_bootstrap.evaluate         # scripted replies: tests the verification gate (free)
python -m scripts.catalog_bootstrap.evaluate --live  # the configured model reads the same fake pages (costs cents)
```

It prints precision and recall for status and successors. Only verified predictions count. On
the scripted replies the gate keeps precision at 1.00, with status recall 0.60 and successor
recall 0.67: paraphrased quotes, contradicting statuses, wrong source URLs and wording outside
the status keyword list (for example "Sales … ended") are rejected rather than guessed. Run
`--live` after changing the model or prompt and compare.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `error: cannot enforce the spend cap without a price` | Set `AI_PRICE_TABLE` (see above) or `--model` to a priced model. |
| `error: checkpoint … already has progress` | Add `--resume`, or pass a new `--checkpoint` for a new batch. |
| Many `no_sources` | Fetches refused or 404: check the template URL, robots.txt (`Fetches: {... 'refused_robots': N}` in the summary) and that the host is in `allowed_domains`. |
| Many `queued_unverified` | The pages do not state the status near the catalog number. Check one page by hand; fix the template if it points at a listing page. |
| `failed` outcomes | Job failure (for example `WORKER_NO_DATABASE`). See the worker log lines with the run's `request_id` (`catalog-bootstrap-…`). A resume retries them. |
