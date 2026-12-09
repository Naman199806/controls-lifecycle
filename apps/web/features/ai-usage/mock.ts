/** Offline stand-in for the AI usage API (no API configured): the seeded month from docs/ai-costs.md, one line. */
import type { AiBudget, AiUsage, BudgetState, FeatureUsage, LineUsage, UsageGroup } from "./types";

const grp = (model_calls: number, cache_hits: number, cost_usd: number, p50: number, p95: number): UsageGroup => ({
  calls: model_calls + cache_hits, model_calls, cache_hits, fallbacks: 0, cost_usd,
  input_tokens: model_calls * 2500, output_tokens: model_calls * 400,
  cache_hit_rate: model_calls + cache_hits ? cache_hits / (model_calls + cache_hits) : null, p50_ms: p50, p95_ms: p95,
});
const f = (feature: string, ...rest: Parameters<typeof grp>): FeatureUsage => ({ feature, ...grp(...rest) });

const FEATURES = [
  f("troubleshoot", 280, 120, 6.3, 4200, 9800), f("line_assistant", 120, 30, 2.28, 3600, 8400),
  f("copilot", 54, 6, 2.27, 7500, 15200), f("nameplate", 120, 0, 0.27, 1400, 3100),
  f("voice", 188, 62, 0.28, 900, 2100), f("sop_draft", 30, 0, 0.12, 3800, 7600), f("shift_report", 30, 0, 0.1, 2600, 5200),
];

const line = (line_id: string, name: string, model_calls: number, cache_hits: number, cost_usd: number, p50: number, p95: number): LineUsage => {
  return { ...grp(model_calls, cache_hits, cost_usd, p50, p95), line_id, name };
};

let capUsd: number | null = null;
let alertPct = 80;

const MESSAGES: Record<BudgetState, (p: number | null) => string> = {
  unlimited: () => "No monthly AI budget is set.",
  ok: (p) => `AI spend is within this month's budget (${Math.round(p ?? 0)}% used).`,
  warn: (p) => `AI spend has passed ${alertPct}% of this month's budget (${Math.round(p ?? 0)}% used).`,
  exhausted: () => "This month's AI budget is used up. AI features show search results with citations and no AI-written text until next month or a higher budget; the rest of the app keeps working.",
};

export function mockBudget(): AiBudget {
  const spent = FEATURES.reduce((a, x) => a + x.cost_usd, 0);
  const pct = capUsd ? Math.round((spent * 1000) / capUsd) / 10 : null;
  const state: BudgetState = capUsd == null ? "unlimited" : capUsd <= 0 || spent >= capUsd ? "exhausted"
    : spent * 100 >= capUsd * alertPct ? "warn" : "ok";
  return { month: "2026-12", monthly_cap_usd: capUsd, alert_at_pct: alertPct, spent_usd: spent, pct, state, message: MESSAGES[state](pct) };
}

export function setMockBudget(cap: number | null, alert = 80): AiBudget {
  capUsd = cap;
  alertPct = alert;
  return mockBudget();
}

export function mockUsage(): AiUsage {
  const sum = (k: "calls" | "model_calls" | "cache_hits" | "fallbacks" | "input_tokens" | "output_tokens") => FEATURES.reduce((a, x) => a + x[k], 0);
  const cost = FEATURES.reduce((a, x) => a + x.cost_usd, 0);
  const hits = sum("cache_hits");
  return {
    month: "2026-12", calls: sum("calls"), model_calls: sum("model_calls"), cache_hits: hits, fallbacks: 0,
    cost_usd: cost, input_tokens: sum("input_tokens"), output_tokens: sum("output_tokens"),
    cache_hit_rate: hits / (hits + sum("model_calls")), p50_ms: 2600, p95_ms: 9100,
    by_feature: [...FEATURES].sort((a, b) => b.cost_usd - a.cost_usd),
    by_line: [
      line("line-packaging", "Packaging line", 480, 150, 4.8, 2700, 9300),
      line("line-filling", "Filling line", 340, 100, 3.8, 2600, 9100),
      line("line-capper", "Capper line", 270, 100, 3.02, 2500, 8800),
    ],
    budget: mockBudget(),
    note: "Cost is an estimate: tokens used x list price per model. Cache hits cost nothing. Latency percentiles cover real model calls only.",
  };
}
