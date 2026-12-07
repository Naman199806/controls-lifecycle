# 12 Lifecycle research agent

Goal: keep lifecycle status (active / active mature / end of life / discontinued) fresh with a cited
source, without people. Output is a *proposal* (status: proposed) for the extraction table.

Own: `services/ai/src/ai/lifecycle_research.py`, `services/ai/tests/test_lifecycle_research.py`,
`services/ai/tests/fixtures/lifecycle_*`.
Code against `ai.llm` / `ai.fake` only. No real network in code paths under test.

Requirements
- `Fetcher` Protocol: `fetch(url) -> FetchedPage(url, status, text, fetched_at)`. No built-in
  scraper of any vendor site; production fetcher is injected later.
- `research_lifecycle(llm, fetcher, catalog_number, manufacturer, candidate_urls) -> LifecycleProposal`:
  fetch pages, trim text to the relevant window around the catalog number (deterministic, max ~6k chars
  per page), ask the LLM for JSON {status, status_date, successor_catalog_numbers[], source_url,
  supporting_quote}.
- Deterministic verification (this decides acceptance, not the model): supporting_quote must appear
  verbatim (whitespace-normalized) in the fetched text of source_url; the catalog number must appear
  within 500 chars of the quote; status keyword must be consistent with the quote (e.g. "discontinued"
  / "end of life" / "active mature"). Fails -> proposal.status = "rejected" with reasons.
- Normalize catalog numbers with parser.normalize_catalog_number; successors too.
- Confidence = model confidence capped by verification (unverified -> max 0.3).
- Tests with FakeLLM + fake fetcher pages (synthetic text): verified discontinued w/ successor,
  hallucinated quote rejected, catalog number far from quote rejected, page fetch 404 handled,
  no candidate URLs -> "insufficient_sources".
