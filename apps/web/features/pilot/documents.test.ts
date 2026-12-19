import assert from "node:assert/strict";
import { test } from "node:test";
import { blocksText, buildPdf, buildWordHtml, caseStudyBlocks, loiPackBlocks, QUOTE_BLANK } from "./documents";
import type { Snapshot } from "./types";

const snap = (o: Partial<Snapshot> = {}): Snapshot => ({
  line_id: "l1", name: "Filler 2", digest: "d", recovered_minutes: 270, clean_weeks: 6, flagged_weeks: 1, baseline_weekly_minutes: 105,
  first_week_start: "2027-02-01", last_week_end: "2027-03-14", confidence: "good", confidence_words: "Good: 6 clean weeks.",
  approved_by: "Jo Example", approved_role: "Plant manager", approved_at: "2027-03-15T08:00:00Z", ...o,
});

test("a case study needs approved lines", () => {
  assert.throws(() => caseStudyBlocks([]), /approved numbers only/);
});

test("anonymous by default: no plant, line or approver name", () => {
  const t = blocksText(caseStudyBlocks([snap()], { plantName: "Sample Plant" }));
  assert.ok(!t.includes("Sample Plant") && !t.includes("Filler 2") && !t.includes("Jo Example"));
  assert.ok(t.includes("A pilot plant") && t.includes("Line 1") && t.includes("approved by the plant manager"));
});

test("the name toggle shows the plant and approver", () => {
  const t = blocksText(caseStudyBlocks([snap()], { plantName: "Sample Plant", showName: true }));
  assert.ok(t.includes("Sample Plant: pilot results") && t.includes("Jo Example, Plant manager"));
  assert.ok(blocksText(caseStudyBlocks([snap()], { plantName: " ", showName: true })).includes("A pilot plant"));
});

test("quotes are three blanks and nothing is invented", () => {
  const b = caseStudyBlocks([snap()]);
  assert.equal(b.flatMap((x) => x.paragraphs).filter((p) => p === QUOTE_BLANK).length, 3);
  assert.ok(!/[“”]/.test(blocksText(b)));
  assert.ok(blocksText(b).includes("270.0 minutes recovered over 6 clean weeks"));
});

test("the LOI pack leaves commercial terms blank and names no price", () => {
  const t = blocksText(loiPackBlocks({ plantName: "Sample Plant", lines: ["Filler 2"], criteria: [{ label: "Minutes", target: "to be agreed", found: "" }] }));
  assert.ok(t.includes("Price: ____") && t.includes("Term of the agreement: ____") && t.includes("found so far not measured yet"));
  assert.ok(!/[$€£]\s?\d/.test(t));
  assert.ok(blocksText(loiPackBlocks()).includes("Plant: ____"));
});

test("the PDF is valid, two pages for the LOI pack, and Word output escapes", () => {
  const pdf = new TextDecoder("latin1").decode(buildPdf(loiPackBlocks({ plantName: "A & B <Plant>" }), "footer"));
  assert.ok(pdf.startsWith("%PDF-1.4") && pdf.trimEnd().endsWith("%%EOF"));
  assert.equal((pdf.match(/\/Type \/Page /g) ?? []).length, 2);
  const html = buildWordHtml(loiPackBlocks({ plantName: "A & B <Plant>" }), "footer");
  assert.ok(html.includes("A &amp; B &lt;Plant&gt;") && !html.includes("<Plant>"));
});
