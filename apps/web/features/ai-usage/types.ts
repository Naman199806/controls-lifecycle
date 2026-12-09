/** GET /ai-usage and /ai-usage/budget (services/api/src/api/routes/ai_usage.py, brief 130). Hand-mirrored until
 *  contracts/openapi.json carries them (see PR integration notes). */

export type BudgetState = "unlimited" | "ok" | "warn" | "exhausted";

export interface UsageGroup {
  calls: number;
  model_calls: number;
  cache_hits: number;
  fallbacks: number;
  cost_usd: number;
  input_tokens: number;
  output_tokens: number;
  cache_hit_rate: number | null;
  p50_ms: number | null;
  p95_ms: number | null;
}

export interface FeatureUsage extends UsageGroup { feature: string }
export interface LineUsage extends UsageGroup { line_id: string | null; name: string | null }

export interface AiBudget {
  month: string;
  monthly_cap_usd: number | null;
  alert_at_pct: number;
  spent_usd: number;
  pct: number | null;
  state: BudgetState;
  message: string;
}

export interface AiUsage extends UsageGroup {
  month: string;
  by_feature: FeatureUsage[];
  by_line: LineUsage[];
  budget: AiBudget;
  note: string;
}
