import assert from "node:assert/strict";
import { test } from "node:test";
import {
  changeText, copySummary, copyable, guessMapping, mappingProblems, mergePlans, planLocal, planPmCopy, previewPaste, readPaste, resultText,
  showValue, summaryText, type CopyItem, type PmRow,
} from "./logic";

const rows = [
  { id: "1", label: "Capper: Lubricate", interval_days: 30, owner: null },
  { id: "2", label: "Capper: Check belt", interval_days: 14, owner: ["u1", "Maria"] },
  { id: "3", label: "Filler: Old", interval_days: 7, owner: null, locked: "A retired task is not edited." },
];

test("a preview lists what changes per row, what is already so, and what is left alone", () => {
  const p = planLocal(rows, { interval_days: 14 });
  assert.deepEqual(p.summary, { will_change: 1, already: 1, skipped: 1 });
  assert.deepEqual(p.rows[0].changes, [{ field: "interval_days", before: 30, after: 14 }]);
  assert.equal(p.rows[1].changes.length, 0);
  assert.deepEqual(p.skipped, [{ id: "3", label: "Filler: Old", message: "A retired task is not edited." }]);
  assert.equal(summaryText(p.summary, { one: "task", many: "tasks" }), "1 task will change, 1 already is that way, 1 will be left alone.");
});

test("a field the role may not change is left out of every row and named", () => {
  const p = planLocal(rows, { interval_days: 10, owner: ["u9", "Pat"] }, { owner: "Your role may not assign owners." });
  assert.deepEqual(p.rows[0].changes.map((c) => c.field), ["interval_days"]);
  assert.equal(p.blocked.owner, "Your role may not assign owners.");
});

test("clearing a field is a change, and the same value twice is not", () => {
  const p = planLocal(rows, { owner: null });
  assert.deepEqual(p.rows.map((r) => r.changes.length), [0, 1, 0]);
  assert.equal(planLocal(rows, { owner: ["u1", "Maria"] }).rows[1].changes.length, 0);
});

test("values read in words", () => {
  assert.equal(showValue("interval_days", 1), "every 1 day");
  assert.equal(showValue("interval_days", 30), "every 30 days");
  assert.equal(showValue("owner", ["u1", "Maria Gomez"]), "Maria Gomez");
  assert.equal(showValue("owner", null), "none");
  assert.equal(showValue("criticality", 4), "4 of 5");
  assert.equal(showValue("labels", ["pm", "urgent"]), "pm, urgent");
  assert.equal(changeText({ field: "criticality", before: 2, after: 5 }), "Criticality: 2 of 5 → 5 of 5");
  assert.equal(resultText(3, 1, { one: "task", many: "tasks" }), "Changed 3 tasks. 1 left as it was.");
  assert.equal(resultText(1, 0, { one: "task", many: "tasks" }), "Changed 1 task.");
});

test("one-field plans over the same rows merge into one row each", () => {
  const a = planLocal(rows.slice(0, 2), { interval_days: 5 });
  const b = planLocal(rows.slice(0, 2), { owner: ["u2", "Sam"] }, { });
  const m = mergePlans([a, b]);
  assert.equal(m.rows.length, 2);
  assert.deepEqual(m.rows[0].changes.map((c) => c.field), ["interval_days", "owner"]);
  assert.equal(m.summary.will_change, 2);
});

const T = (id: string, machine: string, title: string, days: number | null, kind = "inspection"): PmRow =>
  ({ id, machine_name: machine, title, kind, interval_days: days, interval_hours: null });

test("copy line to line: new, differs, same and cannot-go, picked one by one", () => {
  const src = [T("1", "Capper", "Lubricate", 30), T("2", "Capper", "Check belt", 7), T("3", "Filler", "Clean", 7), T("4", "Labeler", "Calibrate", 90)];
  const dst = [T("a", "capper", "lubricate", 30), T("b", "Capper", "Check belt", 14)];
  const items = planPmCopy(src, dst, ["Capper", "Filler"]);
  assert.deepEqual(items.map((i) => i.status), ["same", "differs", "new", "blocked"]);
  assert.deepEqual(items[1].changes, [{ field: "interval_days", before: 14, after: 7 }]);
  assert.equal(items[3].why, "The other line has no machine called Labeler.");
  assert.deepEqual(copyable(items, null).map((i) => i.key), ["2", "3"]);
  assert.deepEqual(copyable(items, new Set(["3", "4", "1"])).map((i) => i.key), ["3"]);
  assert.deepEqual(copySummary(items as CopyItem[]), { new: 1, differs: 1, same: 1, blocked: 1 });
});

test("a paste from Excel is tab separated; a CSV is comma separated; quotes hold line breaks", () => {
  const x = readPaste("Machine\tTask\tDays\nCapper\tLubricate\t30\n\nFiller\t\"Clean\nnozzle\"\t7\n");
  assert.ok(!("error" in x));
  if ("error" in x) return;
  assert.deepEqual(x.headers, ["Machine", "Task", "Days"]);
  assert.deepEqual(x.rows, [["Capper", "Lubricate", "30"], ["Filler", "Clean\nnozzle", "7"]]);
  const c = readPaste('Part,Qty\n"6ES7, 1",4');
  assert.ok(!("error" in c));
  if (!("error" in c)) assert.deepEqual(c.rows, [["6ES7, 1", "4"]]);
});

test("a bad paste says what to do", () => {
  for (const [text, hint] of [["", "Paste the rows"], ["  \n ", "Paste the rows"], ["Only,headers", "at least one row"]] as const) {
    const r = readPaste(text);
    assert.ok("error" in r && r.error.includes(hint), text);
  }
  const big = readPaste("a\tb\n" + "1\t2\n".repeat(501));
  assert.ok("error" in big && big.error.includes("500"));
});

test("columns map by the fixed synonym table: unknown ones are skipped and one field has one column", () => {
  const m = guessMapping("pm", ["Equipment", "PM Task", "Days", "Interval (days)", "Notes"]);
  assert.deepEqual(m, { Equipment: "machine", "PM Task": "title", Days: "interval_days", "Interval (days)": "", Notes: "" });
  assert.deepEqual(mappingProblems("pm", ["Equipment", "PM Task"], { Equipment: "machine", "PM Task": "title" }), {});
  const p = mappingProblems("pm", ["A", "B"], { A: "machine", B: "machine" });
  assert.ok(p.A.includes('"B"') && p.B.includes('"A"') && p["required:title"]);
  assert.ok(mappingProblems("spares", ["A"], { A: "colour" }).A.includes("colour"));
});

test("the preview shows each row as it will be stored, with its own problems", () => {
  const p = readPaste("Machine\tTask\tType\tDays\nCapper\tLubricate\tlubrication\t30\nNope\tX\t\t5\nCapper\tCheck\tdance\t7\nCapper\tNo interval\t\t\nCapper\tBad\t\tabc");
  assert.ok(!("error" in p));
  if ("error" in p) return;
  const out = previewPaste("pm", p, guessMapping("pm", p.headers), ["Capper"]);
  assert.deepEqual(out[0], { n: 1, cells: { machine: "Capper", title: "Lubricate", kind: "lubrication", interval_days: "30" }, problems: [] });
  assert.deepEqual(out.map((r) => r.problems.length), [0, 1, 1, 1, 1]);
  assert.ok(out[1].problems[0].includes('no machine called "Nope"'));
  assert.ok(out[2].problems[0].includes("not a task kind"));
  assert.equal(previewPaste("pm", p, guessMapping("pm", p.headers), ["Capper"], 2).length, 2);
});

test("machines and spares previews", () => {
  const m = readPaste("Name\tCriticality\nNew\t4\nOld\t9\nexisting\t2");
  const s = readPaste("Part number\tQty\n6ES7 214\t4\n\tx\n1756-L83E\tmany");
  assert.ok(!("error" in m) && !("error" in s));
  if ("error" in m || "error" in s) return;
  assert.deepEqual(previewPaste("machines", m, guessMapping("machines", m.headers), ["Existing"]).map((r) => r.problems.length), [0, 1, 1]);
  assert.deepEqual(previewPaste("spares", s, guessMapping("spares", s.headers)).map((r) => r.problems.length), [0, 2, 1]);
});
