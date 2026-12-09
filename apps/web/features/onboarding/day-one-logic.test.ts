import { test } from "node:test";
import assert from "node:assert/strict";
import { BASIS_LABEL, codeToConfirm, machineChoices, readSummary, rulesLine, tiles } from "./day-one-logic";
import { DEMO_DAY_ONE } from "./day-one-demo";

test("readSummary says what was skipped, filled and left out", () => {
  assert.equal(readSummary(DEMO_DAY_ONE.files.work_orders!),
    "Read 14 rows from the header on row 5; skipped 7 title, blank or total rows and 1 duplicate; left out 1 row with no date or part number.");
  assert.equal(readSummary({ ...DEMO_DAY_ONE.files.work_orders!, junk_rows: 0, duplicate_rows: 0, rows_left_out: 0, rows_read: 1,
    merged_cells: 9, sheet: "Orders" }), 'Read 1 row from the header on row 5 of sheet "Orders"; filled 9 merged cells.');
});

test("rulesLine lists how values were read, most first", () => {
  assert.equal(rulesLine("Dates", { iso: 2, month_first: 17, excel_serial: 2, month_name: 3 }),
    "Dates: 17 month first, 3 with month names, 2 Excel serial numbers, 2 ISO.");
  assert.equal(rulesLine("Downtime", {}), null);
  assert.equal(rulesLine("Downtime", undefined), null);
});

test("machineChoices: candidates first with their score, then the other machines", () => {
  const review = DEMO_DAY_ONE.machines_review[1];
  const got = machineChoices(review, [{ id: "m-r4", name: "Robot 4" }, { id: "m-c2", name: "Conveyor 2" }]);
  assert.deepEqual(got, [{ id: "m-c2", label: "Conveyor 2 (match 70%)" }, { id: "m-r4", label: "Robot 4" }]);
});

test("tiles and confirm code", () => {
  const t = tiles(DEMO_DAY_ONE);
  assert.equal(t[1].value, 1);
  assert.equal(t[3].value, 2);
  assert.equal(codeToConfirm(DEMO_DAY_ONE.suggestions[0], undefined), "COMMS-LOSS-HMI");
  assert.equal(codeToConfirm(DEMO_DAY_ONE.suggestions[0], " hmi comms "), "HMI-COMMS");
  assert.equal(codeToConfirm(DEMO_DAY_ONE.suggestions[0], "  "), "COMMS-LOSS-HMI");
  assert.equal(BASIS_LABEL.fault_code_in_text, "Code in the text");
});

test("tile hours are rounded like the report", () => {
  assert.equal(tiles(DEMO_DAY_ONE)[2].hint, "7.8 hours lost");
});
