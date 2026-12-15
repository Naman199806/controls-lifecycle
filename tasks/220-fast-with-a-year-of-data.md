# 220 Fast with a year of data

Why: a real pilot brings months of 1-second signals, thousands of stops and tickets, and dozens of lines. Pages that feel instant on sample data can take seconds on real data. We need to know now, not in front of a plant.

Own: `services/plantsim` (a "big plant" generator only), `tests/perf/**` (new), indexes and queries in `services/api`/`packages/store` where measurements show a problem, pagination in list views that lack it, browser specs under your own names. Change behaviour only to make it faster; same results.

1. **Big plant data set:** generate 1 year for 1 company, 3 plants, 30 lines, 300 machines: 1 s signals summarised as the collector stores them, ~200k stops, 50k tickets with comments, 5k work orders, line book history. Deterministic seed.
2. **Budgets (p95, on the CI runner):** line home < 800 ms, plant overview < 1.2 s, tickets list < 600 ms, machine page < 800 ms, weekly review < 1.5 s, search < 400 ms; API list endpoints < 300 ms per page.
3. **Measure first:** a perf test runs each page/endpoint against the big data set and writes a table (p50/p95, query count, rows scanned). Fix the worst first: missing indexes, N+1 queries, unpaginated lists, client-side sorting of big arrays, charts drawing every point (downsample).
4. **Guard:** a CI job (nightly + on PRs touching store/api) fails if a budget is exceeded by more than 20%.
5. Report the before/after table in the PR.

Done means: perf job green, store/API tests, web tests, tsc. Normal PR. Report under 200 words.
