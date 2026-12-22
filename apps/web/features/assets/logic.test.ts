import assert from "node:assert/strict";
import { test } from "node:test";
import { defaultPlantId,
  aiStatusText, categoryLabel, categorySummary, confidenceLabel, evidenceSource, fileProblem, mappingProblems, optionFields,
  previewCells,
} from "./logic";

test("fileProblem accepts csv and xlsx, refuses legacy xls and others", () => {
  assert.equal(fileProblem({ name: "reg.csv", size: 10 }), null);
  assert.equal(fileProblem({ name: "REG.XLSX", size: 10 }), null);
  assert.match(fileProblem({ name: "reg.xls", size: 10 })!, /\.xlsx or \.csv/);
  assert.match(fileProblem({ name: "reg.pdf", size: 10 })!, /\.csv or \.xlsx/);
  assert.match(fileProblem({ name: "reg.csv", size: 0 })!, /empty/);
  assert.match(fileProblem({ name: "reg.csv", size: 26 * 1024 * 1024 })!, /25 MB/);
});

test("mappingProblems needs an id, something describing, and no reused column", () => {
  assert.deepEqual(mappingProblems({ external_id: "Tag", description: "What" }, ["external_id"]), []);
  const p = mappingProblems({ serial: "SN" }, ["external_id"]);
  assert.equal(p.length, 2);
  assert.match(p[0], /Asset ID/);
  assert.match(p[1], /description, manufacturer or model/);
  assert.match(mappingProblems({ external_id: "A", model: "A" }, ["external_id"])[0], /used for both Asset ID and Model/);
});

test("optionFields drops empty mappings and sends plant and AI choice", () => {
  assert.deepEqual(optionFields({ format: "auto", columnMap: { model: "" }, plantId: "", normalize: true }),
    { format: "auto", normalize: "true" });
  assert.deepEqual(optionFields({ format: "generic", columnMap: { external_id: "Tag" }, plantId: "p1", normalize: false }),
    { format: "generic", normalize: "false", column_map: '{"external_id":"Tag"}', plant_id: "p1" });
});

test("aiStatusText never implies a suggestion is applied", () => {
  assert.match(aiStatusText("done", 2, 2), /2 AI suggestions waiting for review\. Nothing is applied/);
  assert.match(aiStatusText("done", 1, 1), /1 AI suggestion waiting/);
  assert.match(aiStatusText("not_configured", 0, 3), /3 rows stay unmatched/);
  assert.match(aiStatusText("not_needed", 0, 0), /fixed rules/);
  for (const s of ["done", "partial", "skipped", "not_configured", "failed", "not_needed"] as const) {
    assert.doesNotMatch(aiStatusText(s, 1, 1), /compatible|safe to install/i);
  }
});

test("labels and evidence source", () => {
  assert.equal(categoryLabel("compressor"), "Air compressor or dryer");
  assert.equal(categoryLabel("nope"), "Other");
  assert.equal(confidenceLabel(0.824), "82% confidence");
  assert.equal(confidenceLabel(4), "100% confidence");
  assert.equal(evidenceSource({ evidence: [{ id: "e", kind: "text_span", locator: { file: "m.csv", row: 3 } }] }), "m.csv · row 3");
  assert.equal(evidenceSource({ evidence: [] }), "Imported file");
  assert.deepEqual(previewCells({ A: 1, B: "x" }, ["A", "C"]), ["1", ""]);
  assert.deepEqual(categorySummary({ pump: 1, compressor: 2, conveyor: 1 }).map((c) => c.key), ["compressor", "conveyor", "pump"]);
});

test("a company with one plant imports into it, not into a new \"Asset register\" plant (brief 325)", () => {
  assert.equal(defaultPlantId([{ id: "p1" }], ""), "p1");
  assert.equal(defaultPlantId([{ id: "p1" }, { id: "p2" }], ""), "");
  assert.equal(defaultPlantId([], ""), "");
  assert.equal(defaultPlantId([{ id: "p1" }], "p9"), "p9");   // a plant already chosen stays
});
