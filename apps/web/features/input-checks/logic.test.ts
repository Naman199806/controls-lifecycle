import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import {
  beforeSaveText, countDecisions, decideLocally, decisionBody, fixLabel, fixProblem, flagsByRef, formatValue,
  importSummary, importTitle, RULE_SHORT, withDecision,
} from "./logic";
import type { InputChecksImport, InputChecksResult } from "./types";

// The offline samples are the API's real answers for synthetic data (pinned by
// services/api/tests/test_input_checks_routes_db.py::test_web_sample_matches_the_rules).
const read = <T,>(name: string): T => JSON.parse(readFileSync(join(import.meta.dirname, name), "utf8"));
const IMPORT = read<InputChecksImport>("sample-import.json");
const BEFORE = read<InputChecksResult>("sample-before-save.json");

test("the before-save sample says what looks unusual and blocks nothing", () => {
  assert.equal(BEFORE.blocking, false);
  assert.equal(beforeSaveText(BEFORE.flags),
    "This looks unusual: 900 min is longer than any stop on this line (max 210). It is also more than 8 hours (480 min). Save anyway or fix it.");
  assert.equal(beforeSaveText([]), null);
});

test("several flags on one entry make one sentence", () => {
  const [a, b] = IMPORT.rows.slice(0, 2).map((r) => r.flags[0]);
  assert.equal(beforeSaveText([a, b]),
    "This looks unusual: 900 min is longer than any stop on this line (max 210). It is also more than 8 hours (480 min). Also, it overlaps another stop on the same machine (row 4, 08:20 to 08:40 UTC) by 10 min. Save anyway or fix it.");
  const m = flagsByRef([a, b, { ...a, rule: "stop_overlap" }]);
  assert.deepEqual([...m.values()].map((x) => x.length), [2, 1]);
});

test("the import sample: every flag names its rule and numbers", () => {
  assert.equal(IMPORT.flagged, 4);
  assert.deepEqual(IMPORT.rows.map((r) => r.source_row), [2, 3, 4, 5]);
  for (const r of IMPORT.rows) for (const f of r.flags) {
    assert.ok(RULE_SHORT[f.rule] && f.source && Object.keys(f.numbers).length);
  }
  assert.equal(importSummary(IMPORT), "5 rows checked, 4 flagged, 4 still to decide.");
  assert.equal(importSummary({ checked: 3, flagged: 0, decisions: IMPORT.decisions }), "3 rows checked, nothing looks unusual.");
});

test("fix values are checked before they are sent", () => {
  const stop = IMPORT.rows[0];
  assert.equal(fixLabel(stop), "Correct duration (min)");
  assert.equal(fixProblem(stop, ""), "Type the correct value.");
  assert.equal(fixProblem(stop, "abc"), "Type a number.");
  assert.equal(fixProblem(stop, "-5"), "It cannot be below 0.");
  assert.equal(fixProblem(stop, "900"), "That is the value already stored.");
  assert.equal(fixProblem(stop, "90"), null);
  assert.equal(fixProblem({ record_kind: "count", value: 10 }, "9.5"), "Type a whole number.");
  assert.equal(fixProblem({ record_kind: "reading", value: 8 }, "-3,5"), null);
  assert.equal(fixLabel({ record_kind: "reading", value_unit: "degC" }), "Correct value (degC)");
});

test("decide, fix, then keep: counts and values follow, the file's value comes back", () => {
  const row = IMPORT.rows[0];
  const body = decisionBody(IMPORT, row, "fix", " 90 ", " typed 900 for 90 ");
  assert.deepEqual(body, {
    record_kind: "stop", record_id: row.record_id, decision: "fix", value: 90, rules: ["stop_too_long"],
    note: "typed 900 for 90", import_kind: "mes", import_id: IMPORT.import_id,
  });
  const fixed = withDecision(IMPORT, decideLocally(row, body, new Date("2026-12-10T00:00:00Z")));
  assert.equal(fixed.rows[0].value, 90);
  assert.equal(fixed.rows[0].decision?.old_value, 900);
  assert.deepEqual(fixed.decisions, { undecided: 3, keep: 0, fix: 1, exclude: 0 });
  const kept = withDecision(fixed, decideLocally(fixed.rows[0], decisionBody(fixed, fixed.rows[0], "keep")));
  assert.equal(kept.rows[0].value, 900);
  assert.equal(kept.rows[0].decision?.old_value, null);
  assert.deepEqual(countDecisions(kept.rows), { undecided: 3, keep: 1, fix: 0, exclude: 0 });
  assert.equal(decisionBody(IMPORT, row, "exclude").value, null);
});

test("formatting", () => {
  assert.equal(formatValue(900, "min"), "900 min");
  assert.equal(formatValue(4500, "parts"), "4,500 parts");
  assert.equal(formatValue(80.125, ""), "80.13");
  assert.equal(formatValue(null, "min"), "—");
  assert.equal(importTitle("downtime"), "Stops");
  assert.equal(importTitle("process"), "Process readings");
});
