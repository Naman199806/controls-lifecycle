/** How a rules-engine verdict is shown. Pure, so the trust rules are unit-tested.
 *  Only the rule engine can produce "Compatible", and only with at least one cited rule.
 *  Anything else (missing, unknown result, no citations) is shown as "Needs review". */
import type { Verdict } from "../../lib/types";

export type RuleVerdictKey = "compatible" | "not_compatible" | "needs_review";

export const RULE_VERDICT_LABEL: Record<RuleVerdictKey, string> = {
  compatible: "Compatible",
  not_compatible: "Not compatible",
  needs_review: "Needs review",
};

export function ruleVerdictKey(v: Pick<Verdict, "result" | "citations"> | null | undefined): RuleVerdictKey {
  if (!v) return "needs_review";
  const cited = (v.citations ?? []).length > 0;
  if (v.result === "compatible") return cited ? "compatible" : "needs_review";
  if (v.result === "not_compatible") return "not_compatible";
  return "needs_review";
}

/** "Rule verdict: Needs review" — the exact text the UI shows. */
export function ruleVerdictText(v: Pick<Verdict, "result" | "citations"> | null | undefined): string {
  return `Rule verdict: ${RULE_VERDICT_LABEL[ruleVerdictKey(v)]}`;
}
