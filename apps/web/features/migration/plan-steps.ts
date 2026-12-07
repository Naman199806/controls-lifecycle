/** Step list for the migration plan, derived only from the rule-engine ranking (no AI).
 *  Effort comes from how much program logic references the part; risk from the rule verdict. */
import { ruleVerdictKey } from "../verdict/rule-verdict";
import type { RankedOption } from "../../lib/types";

export type Level = "low" | "medium" | "high";

export interface PlanStep {
  title: string;
  detail: string;
  candidate?: string;
  effort: Level;
  risk: Level;
}

export function effortFor(programRefs: number, sameCatalog: boolean): Level {
  if (sameCatalog && programRefs === 0) return "low";
  if (programRefs > 5) return "high";
  return programRefs > 0 || !sameCatalog ? "medium" : "low";
}

export function riskFor(o: Pick<RankedOption, "verdict">): Level {
  const k = ruleVerdictKey(o.verdict);
  return k === "compatible" ? "low" : k === "needs_review" ? "medium" : "high";
}

const base = (c: string) => c.trim().toUpperCase().replace(/\s+/g, "").split("/")[0];

export function planSteps(installed: string, ranked: RankedOption[]): PlanStep[] {
  const usable = ranked.filter((r) => ruleVerdictKey(r.verdict) !== "not_compatible");
  const top = usable[0];
  const steps: PlanStep[] = [
    { title: "Back up the controller project", detail: "Save the current project and note firmware before any change.", effort: "low", risk: "low" },
  ];
  if (!top) {
    steps.push({ title: "Find a candidate that passes the rules",
      detail: "No candidate passed the rule check. Add other catalog numbers or ask an engineer.", effort: "medium", risk: "high" });
    return steps;
  }
  const refs = top.program_refs?.length ?? 0;
  const same = base(top.candidate) === base(installed);
  steps.push({
    title: `Order or pull ${top.candidate}`,
    detail: top.spares > 0 ? `${top.spares} on the shelf.` : "No spare on the shelf; check lead time.",
    candidate: top.candidate, effort: top.spares > 0 ? "low" : "medium", risk: riskFor(top),
  });
  steps.push({
    title: refs ? `Update ${refs} program reference${refs === 1 ? "" : "s"}` : "Confirm program references",
    detail: refs ? "Logic refers to this module; change and test each reference." : "No references found; confirm on site before the swap.",
    candidate: top.candidate, effort: effortFor(refs, same), risk: riskFor(top),
  });
  steps.push({ title: "Install and verify on site", detail: "Swap during a planned stop, then check I/O and comms against the cited rules.",
    candidate: top.candidate, effort: same ? "low" : "medium", risk: riskFor(top) });
  return steps;
}

const LEVEL = { low: "Low", medium: "Medium", high: "High" } as const;
const WORD = { compatible: "Compatible", needs_review: "Needs review", not_compatible: "Not compatible" } as const;

/** Markdown for "Copy as markdown": rule ranking, steps, then the AI-written plan (labelled). */
export function planMarkdown(installed: string, ranked: RankedOption[], steps: PlanStep[], aiPlan: string | null): string {
  const out = [
    `# Migration plan for ${installed}`,
    "",
    "## Candidates (rule verdicts)",
    "",
    ...ranked.map((r) => {
      const ids = (r.verdict.citations ?? []).map((c) => c.rule_id);
      return `- ${r.candidate}: Rule verdict: ${WORD[ruleVerdictKey(r.verdict)]}${ids.length ? ` (${ids.join(", ")})` : ""}; spares ${r.spares}`;
    }),
    "",
    "## Steps",
    "",
    ...steps.map((s, i) => `${i + 1}. **${s.title}** (effort ${LEVEL[s.effort]}, risk ${LEVEL[s.risk]}). ${s.detail}`),
  ];
  if (aiPlan) out.push("", "## Plan notes (AI suggestion, needs review)", "", aiPlan.trim());
  return out.join("\n") + "\n";
}
