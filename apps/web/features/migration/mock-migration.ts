/** Offline stand-in for POST /migration/plan, plus the deterministic ranking used as fallback.
 *  Verdicts come from mockVerdict (cited, synthetic rules); the plan text only refers to them. */
import { mockVerdict } from "../../lib/mock-verdict";
import type { Citation, MigrationPlanRequest, MigrationPlanResponse, RankedOption } from "../../lib/types";

/** Demo successor links (synthetic). The real successor data lives server-side. */
const SUCCESSORS: Record<string, string[]> = {
  "1756-ENBT": ["1756-EN2T"],
  "1756-L61": ["1756-L83E", "1756-L81E"],
  "1756-L62": ["1756-L83E"],
  "1756-IB16": ["1756-IB16I"],
  "6ES7 315-2AG10-0AB0": ["6ES7 515-2AM02-0AB0"],
};

const base = (c: string) => c.trim().toUpperCase().replace(/\s+/g, " ").split("/")[0];

export function successorsFor(catalog: string): string[] {
  return SUCCESSORS[base(catalog)] ?? [];
}

export function parseCandidates(text: string): string[] {
  return [...new Set(text.split(/[,\n]/).map((s) => s.trim()).filter(Boolean))];
}

const ORDER = { compatible: 0, needs_review: 1, not_compatible: 2 } as const;

export function sortRanked(list: RankedOption[]): RankedOption[] {
  return [...list].sort((a, b) => ORDER[a.verdict.result] - ORDER[b.verdict.result] || b.spares - a.spares);
}

/** rule_id -> citation, collected from every ranked verdict. */
export function citationMap(ranked: RankedOption[]): Map<string, Citation> {
  const m = new Map<string, Citation>();
  for (const r of ranked) for (const c of r.verdict.citations ?? []) if (!m.has(c.rule_id)) m.set(c.rule_id, c);
  return m;
}

const WORD = { compatible: "passes the rules", needs_review: "needs engineer review", not_compatible: "fails the rules" } as const;

export function mockMigrationPlan(req: MigrationPlanRequest): MigrationPlanResponse {
  const installed = { ...req.installed, vendor: req.installed.vendor ?? "" };
  const ranked = sortRanked(req.candidates.map((c) => ({
    candidate: c.catalog_number, spares: 0, program_refs: [], verdict: mockVerdict(installed, c),
  })));
  const lines = [
    `# Migration options for ${req.installed.catalog_number}`,
    "",
    "Draft plan (offline demo text). Check each step against the cited rules.",
    "",
    ...ranked.map((r, i) => {
      const ids = (r.verdict.citations ?? []).map((c) => c.rule_id);
      return `${i + 1}. **${r.candidate}** ${WORD[r.verdict.result]}${ids.length ? ` (${ids.join(", ")})` : ""}.`;
    }),
    "",
    "- Back up the controller project before any change.",
    "- Confirm firmware and program references on site.",
  ];
  return { ranked, plan_markdown: lines.join("\n"), warnings: [] };
}
