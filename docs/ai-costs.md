# AI costs, caching and the monthly budget (brief 130)

The plan targets 80% gross margin at $6,000 per line per year ($500 per line per month). AI calls are the biggest
variable cost, so every answer is metered, repeat questions are free while their sources are unchanged, and each
company has a monthly budget that degrades AI gracefully instead of failing.

## How it works

| Piece | Where | What it does |
|---|---|---|
| Metering | `ai.core.metering.MeteredLLM` | Wraps any `LLMClient`. A feature name is required. One `ai_usage` row per answer path: model, tokens, estimated cost, latency, cache hit, budget fallback. A failing sink never breaks an answer. No prompt text is stored. |
| Cache | `ai.core.cache.CachedLLM` | Key = feature + normalised question + the **id and revision of every cited source**. A new manual revision, PLC program revision or storeroom import changes the key, so the old answer is never served. The tenant id is in the key and each company has its own partition. Only text answers with at least one source are cached; tool-call turns, fallbacks and answers with nothing to invalidate on are not. 24 h expiry as a belt. |
| Model routing | `ai.core.metering.ModelRoutes` (`$AI_MODEL_ROUTES` JSON overrides) | `small` tier (Haiku) for classification, extraction, drafting and summaries; `large` tier (Sonnet) only for `troubleshoot`, `fault_trace`, `copilot`, `line_assistant`. A feature not in the table uses `small`. |
| Budget | `ai_budget` (cap in USD per calendar month, UTC; alert at 80% by default) | Warn at the alert level, the call still runs. At 100% the model is **not called**: the feature shows `fallback_from_search`, matching sources with citations and no generated text. Cache hits are still served. The rest of the app is unaffected. |
| Admin page | `/settings/ai-usage` (`GET /ai-usage`) | Cost per line and per feature, cache hit rate, p50/p95 latency of real model calls, the budget and its state. Owners and admins only. |

Cost is an estimate: tokens x the list price in `ai.evals.cost` (override with `$AI_PRICE_TABLE`). It is not an invoice.
AI proposes and cites; nothing here decides compatibility or safety, and nothing writes to a PLC, MES or CMMS.

## Cost per line, from a seeded month

Seed: `tests/e2e/test_ai_usage.py` (`MONTH`, `LINES`). A typical line in a month: 400 troubleshoot questions, 150 line
assistant, 60 copilot, 120 nameplate reads, 250 voice, 30 SOP drafts, 30 shift reports. Three lines at different
activity (Filling 1.0x, Capper 0.6x, Packaging 1.5x). Prices: Sonnet $3 / $15 and Haiku $1 / $5 per million input /
output tokens. The test fails if these figures drift from the seed.

| Line | AI cost per month | Share of $500 line revenue |
|---|---|---|
| Filling line | $9.19 | 1.8% |
| Capper line | $5.50 | 1.1% |
| Packaging line | $13.79 | 2.8% |
| All three lines | $28.49 | 1.9% |

For the typical line: $9.19 per month, about $110 per year, or 1.8% of revenue. The 80% margin leaves $100 of cost per
line per month for everything (hosting, support, AI); AI is under a tenth of that.

What the guardrails are worth on that typical line (same questions, same tokens):

| Setup | AI cost per line per month |
|---|---|
| No cache, Sonnet for everything | $14.03 |
| No cache, routed (small model for drafting and classification) | $12.03 |
| Cache only, Sonnet for everything | $11.02 |
| Cache + routing (what ships) | $9.19 |

The cache hit rates in the seed (10% to 30% on the large-model features, 25% on voice) are assumptions to replace with
the measured rate from the admin page once a pilot has a month of data.

## Budgets: what to set

A first default for a pilot line is **$25 per line per month** with the alert at 80%: about 2.7x the typical cost, so a
busy month warns but does not cut off, while a runaway loop is stopped at $25 per line. Set it per company on the admin
page (`PUT /ai-usage/budget {monthly_cap_usd, alert_at_pct}`); `DELETE` removes the cap.

## Wiring a feature (for the lead / feature briefs)

```python
from api.routes.ai_usage import metered
llm = metered(get_llm(), session, feature="troubleshoot", line_id=line_id)   # records + enforces the budget
cached = CachedLLM(llm, shared_cache)                                        # optional
out = cached.complete_cached(messages, question=q, sources=[SourceRef("manual:<doc>:p12", doc_revision)])
if out.stop_reason == "budget_exhausted":
    show(fallback_from_search(search_hits))                                  # sources with citations, no generated text
```

## Limits and open points

- The in-memory cache is per process. A shared backend (Redis) only has to implement `AnswerCache`.
- Source revisions must come from the feature (document version, program revision, storeroom import id); a feature that
  passes no sources gets no caching, on purpose.
- Latency percentiles cover real model calls only, so a high hit rate does not hide slow answers.
