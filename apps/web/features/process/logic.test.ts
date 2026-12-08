import { test } from "node:test";
import assert from "node:assert/strict";
import { counts, fileProblem, fmtNum, importSummary, nearestIndex, parseSpec, sortParameters, specText, statusOf, yScale } from "./logic";
import { mockProcess, seedProcessDb } from "./mock";
import type { ProcessParameter } from "./types";

const p = (o: Partial<ProcessParameter>): ProcessParameter => ({ ...seedProcessDb().series["pp-temp"].param, ...o });

test("sortParameters puts out of spec, then drifting first", () => {
  const got = sortParameters([p({ id: "a", name: "A", status: "in_control" }), p({ id: "b", name: "B", status: "drifting" }),
    p({ id: "c", name: "C", status: "out_of_spec" }), p({ id: "d", name: "D", status: "insufficient_data" })]);
  assert.deepEqual(got.map((x) => x.id), ["c", "b", "d", "a"]);
  assert.equal(statusOf("weird").label, "weird");
});

test("parseSpec mirrors the API's limit check", () => {
  assert.deepEqual(parseSpec("82", "88", "85"), { lsl: 82, usl: 88, target: 85 });
  assert.deepEqual(parseSpec("", "34", ""), { lsl: null, usl: 34, target: null });
  assert.deepEqual(parseSpec("", "", ""), { lsl: null, usl: null, target: null });
  assert.match(parseSpec("9", "1", "") as string, /below/);
  assert.match(parseSpec("1", "2", "5") as string, /between/);
  assert.match(parseSpec("", "", "5") as string, /at least one/);
  assert.match(parseSpec("x", "", "") as string, /numbers/);
  assert.deepEqual(parseSpec("1,5", "2", ""), { lsl: 1.5, usl: 2, target: null });
});

test("fileProblem accepts CSV up to 20 MB", () => {
  assert.equal(fileProblem({ name: "h.CSV", size: 10 }), null);
  assert.match(fileProblem({ name: "h.xlsx", size: 10 }) ?? "", /csv/);
  assert.match(fileProblem({ name: "h.csv", size: 0 }) ?? "", /empty/);
  assert.match(fileProblem({ name: "h.csv", size: 21 * 1024 * 1024 }) ?? "", /20 MB/);
});

test("yScale covers data and limits with round ticks", () => {
  const s = yScale([84.7, 85.3, 88.4], [85.8, 84.2, 82, 87]);
  assert.ok(s.min <= 82 && s.max >= 88.4);
  assert.ok(s.ticks.length >= 3 && s.ticks.length <= 12);
  assert.deepEqual(yScale([], []).ticks, [0, 0.5, 1]);
  const flat = yScale([5, 5], []);
  assert.ok(flat.min < 5 && flat.max > 5);
});

test("nearestIndex picks the closest sample in time", () => {
  const t = [0, 10, 20, 30];
  assert.equal(nearestIndex(t, 0), 0);
  assert.equal(nearestIndex(t, 0.36), 1);
  assert.equal(nearestIndex(t, 0.5), 2);
  assert.equal(nearestIndex(t, 2), 3);
  assert.equal(nearestIndex([], 0.5), -1);
});

test("formatting", () => {
  assert.equal(fmtNum(null), "—");
  assert.equal(fmtNum(1.2341, 2), "1.23");
  assert.equal(specText({ lsl: null, usl: 34, unit: "s" }), "≤ 34 s");
  assert.equal(specText({ lsl: 1, usl: 2, unit: null }), "1 to 2");
  assert.equal(importSummary({ imported_samples: 1200, parameters: [1, 2], rejected_rows: 1, layout: "wide" }),
    "1,200 samples of 2 parameters imported (wide layout), 1 cell rejected.");
});

test("mock: the demo Cap press has one drifting / out-of-spec parameter and cited flags", () => {
  const db = seedProcessDb();
  const ps = mockProcess.list(db, "mach-press");
  const c = counts(ps);
  assert.equal(c.total, 4);
  const force = ps.find((x) => x.name === "Press force")!;
  assert.equal(force.status, "out_of_spec");
  assert.equal(ps.find((x) => x.name === "Platen temperature")!.status, "in_control");
  assert.equal(ps.find((x) => x.name === "Cycle time")!.status, "drifting");
  const chart = mockProcess.chart(db, force.id, 120);
  assert.ok(chart.downsampled && chart.points.length < chart.total_samples);
  assert.ok(chart.flags.length > 0 && chart.flags.every((f) => /Nelson/.test(f.source)));
  assert.ok(chart.flags[0].start_ts < chart.spec_events[0].start_ts, "SPC warns before the spec breaks");
  const events = mockProcess.events(db, "mach-press").items;
  assert.ok(events.every((e) => e.citation.length > 0));
  assert.deepEqual(mockProcess.list(db, "mach-wrap"), []);
});

test("mock: manual spec re-evaluates; import adds parameters", () => {
  const db = seedProcessDb();
  const p2 = mockProcess.setSpec(db, "pp-temp", { lsl: 179.9, usl: 180.1, target: null });
  assert.equal(p2.status, "out_of_spec");
  assert.equal(p2.spec_source, "manual");
  const r = mockProcess.importCsv(db, "mach-wrap", "w.csv", "ts,Film tension [N]\n2026-12-01T06:00:00Z,12\n2026-12-01T06:05:00Z,abc\nnope,1\n");
  assert.equal(r.imported_samples, 1);
  assert.equal(r.rejected.length, 2);
  assert.equal(r.parameters[0].unit, "N");
  assert.equal(mockProcess.list(db, "mach-wrap").length, 1);
});
