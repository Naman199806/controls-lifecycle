# Runbook: catalog bootstrap

Seeds lifecycle facts (status, end of sale / end of service / last time buy dates, successor) for
common equipment, so a new customer does not see "Unknown" everywhere: PLC modules and drives,
but also compressors, robots, sensors and vision, pneumatics, hydraulics, measuring instruments,
fastening tools and CNC machines. **Nothing is written to the catalog by this tool.** Every result becomes a
proposal in the review queue with the verbatim quote and the source URL; a person confirms or
rejects it in Review, and only a confirmed proposal reaches `lifecycle_record`.

## What it does, per part

1. Takes the next part from the seed lists, skipping parts that already have a lifecycle record and
   parts done in the checkpoint (see "Seed lists" below).
2. Builds candidate URLs from `data/catalog_seeds/sources.json` (vendor URL templates on the
   vendor's own domains).
3. Fetches them politely: allowlisted vendor domains only (https), robots.txt honored for the
   worker's User-Agent `controls-lifecycle-worker`, one request per host every `--min-interval-s`
   seconds (or the site's longer `Crawl-delay`), and 200 pages are cached in the document store
   under the bootstrap tenant (`catalog-bootstrap/pages/…`, reused for 30 days).
4. Runs the worker job `refresh_lifecycle_into_review` in-process: the model proposes, the
   deterministic checks verify (verbatim quote on the page, model/catalog number near it, status
   word in the quote, successors present on the page). Model names match with or without spaces
   and hyphens (`GA37VSD+` finds "GA 37 VSD+"). Dates (`status_date`, `end_of_sale_date`,
   `end_of_service_date`, `last_time_buy_date`) are kept only when the page states them (ISO,
   `31.12.2027`, `12/31/2027` or `December 31, 2027`); others are dropped with a reason. Verified and failed-but-named-status proposals
   go to the review queue; failed ones are shown as unverified and cannot be confirmed.
5. Logs each model call to `llm_call_log` (feature `lifecycle_research`, tokens, cost).
6. Appends the outcome to the checkpoint (`proposed`, `queued_unverified`, `nothing_found`,
   `no_sources`, or `failed`, which a resume retries).

## Seed lists

`data/catalog_seeds/*.csv`, one file per vendor, public model and catalog numbers only:

```
vendor,model_or_catalog_number,category,family
Atlas Copco,GA 37 VSD+,equipment,GA VSD+
Festo,DSBC-32-100-PPVA-N3,pneumatic,DSBC standard cylinder
```

- `vendor` is the full name (the list is `VENDORS` in `scripts/catalog_bootstrap/seeds.py`).
- `category` is a part category from `data/taxonomy/equipment.yml` (`equipment` for a whole
  machine such as a compressor, robot arm or CNC; `sensor`, `pneumatic`, `hydraulic`, `drive`,
  `instrument`, `tool`, `cpu` and so on). A wrong category is a load error with file and line.
- `family` groups the dry-run plan.
- Numbers are normalized and de-duplicated per vendor. The older PLC files
  (`vendor,catalog_number,family`) still load, shown as `uncategorized`.

Vendors: Rockwell Automation (incl. Allen-Bradley PowerFlex), Siemens, Mitsubishi Electric, Atlas
Copco and Kaeser Kompressoren and Ingersoll Rand (compressors; Atlas Copco also fastening tools),
FANUC, ABB, Yaskawa Electric, KUKA (robots; Yaskawa also drives), Keyence, SICK, Cognex (sensors,
vision, safety), Festo, SMC (pneumatics), Parker Hannifin (hydraulics), SEW-Eurodrive, Danfoss
(drives), Mitutoyo, Fluke, Zeiss (measurement), Desoutter (fastening), Haas Automation,
Yamazaki Mazak (CNC). `--vendor` takes the full name or a short one: `atlas-copco`, `fanuc`,
`sew`, `mazak`, `kaeser` (kebab-case name or its first word).

The seed numbers were collected from public catalogs; a wrong or retired number costs one
research call and ends as `nothing_found` or `no_sources`, never as a fact.

## Before the first real batch

- **Check the URL templates by hand.** The dry run prints `URL templates not yet checked by
  hand: …`. For each vendor you plan to run, open one template URL in a browser for a model you
  know. Most equipment templates are the vendor's site search, which may be rendered by
  JavaScript (empty to the fetcher) or disallowed by robots.txt. Replace it with the product or
  lifecycle page pattern you find, then set `"verified": true` for that vendor in
  `sources.json`. If a vendor only publishes lifecycle status behind a login, remove its
  template; its parts then end as `no_sources`. `allowed_domains` must stay the vendor's own
  domains.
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

### A capped first equipment batch on the OpenAI key (target: under $5)

1. `.env`: `AI_PROVIDER=openai`, `OPENAI_API_KEY`, `OPENAI_MODEL` (a small, cheap model is
   enough: the model only proposes, the checks decide), `DATABASE_URL`,
   `CATALOG_BOOTSTRAP_TENANT_ID`, `CATALOG_BOOTSTRAP_USER_ID`, and `AI_PRICE_TABLE` pointing at
   the JSON with that model's current prices (see above).
2. Verify the templates of the vendors in the batch (above). Pick 3 to 5 vendors whose pages work.
3. Dry run and read the worst case:

   ```bash
   python -m scripts.catalog_bootstrap --vendor fanuc --vendor atlas-copco --vendor keyence --limit 60 \
       --checkpoint .data/catalog_bootstrap/equipment-1.jsonl
   ```

   Worst case per part is about (7,500 prompt chars / 3) input tokens plus 1,024 output tokens
   for one source page. Lower `--limit` until the printed worst case is under $5.
4. Run with the cap at $5 (it covers the whole checkpoint, resumes included):

   ```bash
   python -m scripts.catalog_bootstrap --vendor fanuc --vendor atlas-copco --vendor keyence --limit 60 \
       --checkpoint .data/catalog_bootstrap/equipment-1.jsonl --max-spend-usd 5 --yes-spend
   ```

5. Check `Fetches: {...}` in the summary. Many `refused_robots` or `no_sources` mean the
   template needs fixing before the next batch, not more money.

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

The tool never confirms anything. Every proposal waits for a person in Review.

1. Sign in as a member of the curation tenant and open **Review** (or `GET /review/pending`).
   Proposals from this tool have source kind `web_page` and target `lifecycle_record`.
2. For each one, open the source URL and check that the quote is on the page and is about this
   part. Confirm (`POST /review/{id}/confirm`) or reject with a reason
   (`POST /review/{id}/reject`). Unverified proposals cannot be confirmed; reject them or
   research by hand.
3. Spend check: `select sum(cost_usd), count(*) from llm_call_log where feature = 'lifecycle_research'
   and created_at > now() - interval '1 day';`
4. Batch summary: `checkpoint.jsonl` has one line per part with outcome, extraction id and cost.

### In bulk

There is no "confirm all": each confirm is a person's decision. To get through a few hundred
proposals quickly:

1. Triage with SQL (as the curation tenant, or service role filtered by its `tenant_id`):

   ```sql
   select payload->>'manufacturer' as vendor, payload->>'verified' as verified, count(*)
   from extraction
   where status = 'proposed' and target_table = 'lifecycle_record'
   group by 1, 2 order by 1, 2;
   ```

2. Export a review sheet: one row per proposal with the quote and the source URL (psql: put
   the whole `\copy` command on one line; it is wrapped here for reading).

   ```sql
   \copy (select id, payload->>'manufacturer' as vendor, payload->>'catalog_number' as model,
          payload->>'lifecycle_status' as status, payload->>'end_of_service_date' as end_of_service,
          payload->>'last_time_buy_date' as last_time_buy, payload->>'successor_catalog_numbers' as successors,
          payload->>'supporting_quote' as quote, payload->>'source_url' as url, payload->>'verified' as verified
          from extraction where status = 'proposed' and target_table = 'lifecycle_record'
          order by 2, 3) to 'review-sheet.csv' csv header
   ```

3. The reviewer opens each URL, checks the quote, and writes `confirm` or `reject: <reason>` in
   a new column. Unverified rows can only be rejected.
4. Apply the sheet with the API, one call per row, with a token or API key that has
   `review:write` (`POST /review/{id}/confirm` or `POST /review/{id}/reject` with
   `{"reason": "..."}`). A row that fails (`STORE_INVALID_TRANSITION`) was already decided or
   is unverified; leave it.

Confirm stores the status, source and successors. The end of service and last time buy dates stay
in the proposal payload and the review sheet until the confirm route also writes them to
`lifecycle_record` (columns `end_of_service`, `last_time_buy` exist).

## Measuring the extraction (eval)

`data/catalog_seeds/eval/lifecycle_eval.json` is a small synthetic labelled set (fake pages):
PLC modules (`c..`) and other equipment (`e..`: compressors, robots, sensors, safety scanners,
pneumatics, drives, instruments, fastening tools, hydraulics, CNC), each tagged with its part
category.

```bash
python -m scripts.catalog_bootstrap.evaluate         # scripted replies: tests the verification gate (free)
python -m scripts.catalog_bootstrap.evaluate --live  # the configured model reads the same fake pages (costs cents)
```

It prints precision and recall for status and successors, then status precision and recall per
category. Only verified predictions count. On the scripted replies the gate keeps precision at
1.00 everywhere, with status recall 0.67 and successor recall 0.69: paraphrased quotes,
contradicting statuses, quotes without a status word, statements about another model, wrong
source URLs and wording outside the status keyword list (for example "Production … ended" or
"retired") are rejected rather than guessed. Run `--live` after changing the model or prompt and
compare per category.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `error: cannot enforce the spend cap without a price` | Set `AI_PRICE_TABLE` (see above) or `--model` to a priced model. |
| `error: checkpoint … already has progress` | Add `--resume`, or pass a new `--checkpoint` for a new batch. |
| Many `no_sources` | Fetches refused or 404: check the template URL, robots.txt (`Fetches: {... 'refused_robots': N}` in the summary) and that the host is in `allowed_domains`. |
| Many `queued_unverified` | The pages do not state the status near the catalog number. Check one page by hand; fix the template if it points at a listing page. |
| `error: …csv:N: category '…' is not a part category` | Use a key from `part_categories` in `data/taxonomy/equipment.yml`. |
| `URL templates not yet checked by hand` | Verify the vendor's template, then set `"verified": true` in `sources.json`. |
| `failed` outcomes | Job failure (for example `WORKER_NO_DATABASE`). See the worker log lines with the run's `request_id` (`catalog-bootstrap-…`). A resume retries them. |
