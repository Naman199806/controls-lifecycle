# 262 Explain this number

Why: engineers distrust a KPI they can't trace. `features/metric-source` has definitions but no one-click explanation where the number is shown.

Own: `features/metric-source/**` and a MetricValue popover (backwards-compatible).

1. **Click any KPI** (MetricValue) to see:
   - the formula in words and symbols, with its cited definition;
   - the inputs with their values for this period;
   - the data source and freshness (from data-health);
   - the 8-week trend (249 sparkline);
   - and 'what moved it' — the top 3 contributing stops or lines by minutes. That last part is deterministic arithmetic, not a guess.
2. **Disagreements:** if two pages would show different values, show both, with why (period, scope).
3. **AI** may only phrase the explanation (`packages/ai`, FakeLLM in tests); the numbers come from rules.
4. **Copy as text** for emails.
5. **Tests:** contribution math unit tests with synthetic data; spec `specs/explain-number.spec.ts` on OEE and downtime minutes.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own browser spec with `--workers=1`. Use the 248 tokens, 249 charts, 250 DataTable and 252 form kit. Read the existing feature first and improve it; do not build a second one. Normal PR, report under 200 words.
