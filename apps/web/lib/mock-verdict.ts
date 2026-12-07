/** Offline stand-in for POST /verdict. Deterministic, and every citation is marked synthetic:
 *  the real rules and their sources live server-side. */
import type { CandidateIn, Citation, Device, Verdict } from "./types";

const cite = (rule_id: string, source_note: string): Citation => ({
  rule_id, source_note, source_url: `https://example.com/rules/${rule_id}`, synthetic: true,
});

const norm = (s?: string | null) => (s ?? "").trim().toUpperCase().replace(/\s+/g, "");
/** "1756-IB16/A" -> "1756-IB16" (series suffix stripped, as the parser does). */
const base = (s?: string | null) => norm(s).replace(/\/[A-Z]$/, "");

export function mockVerdict(installed: Device, candidate: CandidateIn): Verdict {
  const want = base(installed.catalog_number), got = base(candidate.catalog_number);
  if (!got) {
    return { result: "needs_review", reasons: ["No candidate catalog number given."], citations: [], rule_ids: [] };
  }
  if (want !== got) {
    const c = cite("MOCK-CAT-001", "Demo rule: a replacement must have the same base catalog number.");
    return { result: "not_compatible", reasons: [`Catalog number ${got} does not match installed ${want}.`], citations: [c], rule_ids: [c.rule_id] };
  }
  const reasons: string[] = [], citations: Citation[] = [];
  const iS = norm(installed.series), cS = norm(candidate.series);
  if (!iS || !cS) {
    reasons.push("Series unknown on one side; confirm on the nameplate.");
    citations.push(cite("MOCK-SER-002", "Demo rule: series must be known to confirm a drop-in replacement."));
  } else if (iS !== cS) {
    reasons.push(`Series ${cS} differs from installed series ${iS}.`);
    citations.push(cite("MOCK-SER-001", "Demo rule: a different series needs an engineering review."));
  }
  const iF = norm(installed.firmware), cF = norm(candidate.firmware);
  if (iF && cF && iF !== cF) {
    reasons.push(`Firmware ${cF} differs from installed firmware ${iF}.`);
    citations.push(cite("MOCK-FW-001", "Demo rule: a firmware difference needs a flash or a review."));
  }
  if (reasons.length) return { result: "needs_review", reasons, citations, rule_ids: citations.map((c) => c.rule_id) };
  const c = cite("MOCK-CAT-000", "Demo rule: same catalog number and series is a drop-in replacement.");
  return { result: "compatible", reasons: ["Same catalog number and series as the installed device."], citations: [c], rule_ids: [c.rule_id] };
}
