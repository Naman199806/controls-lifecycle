import { test } from "node:test";
import assert from "node:assert/strict";
import { buildHistory, countByKind, filterHistory, KIND_LABEL } from "./history";

test("one dated timeline, newest first, every source linked", () => {
  const h = buildHistory({
    machineId: "m1", lineId: "l1",
    incidents: [{ id: "i1", title: "Cap jam", status: "open", started_at: "2026-12-07T08:00:00Z", fault_code: "E-415" }],
    workOrders: [{ id: "w1", external_id: "WO-9", opened_at: "2026-12-01T08:00:00Z", description: null, downtime_minutes: 42.4, is_failure: true }],
    plcVersions: [{ id: "v1", imported_at: "2026-12-05T08:00:00Z", filename: "press.L5X", note: null }],
    loto: [{ id: "r1", locked_at: "2026-12-06T08:00:00Z", reason: "Change gripper", status: "released" }],
    pms: [{ id: "p1", title: "Grease spindle", last_done_at: "2026-12-03T00:00:00Z" }, { id: "p2", title: "Never", last_done_at: null }],
  });
  assert.deepEqual(h.map((e) => e.kind), ["incident", "loto", "plc_change", "pm_done", "work_order"]);
  assert.equal(h[0].detail, "E-415 · open");
  assert.equal(h[1].href, "/lines/l1/loto/r1");
  assert.equal(h[4].title, "Work order WO-9");
  assert.equal(h[4].detail, "failure · 42 min down");
});

test("bad dates are dropped and the list is bounded", () => {
  const h = buildHistory({ machineId: "m", incidents: Array.from({ length: 5 }, (_, i) => ({ id: `${i}`, title: "x", status: "open", started_at: i ? `2026-12-0${i}T00:00:00Z` : "nope", fault_code: null })) }, 3);
  assert.equal(h.length, 3);
  assert.equal(h[0].at, "2026-12-04T00:00:00Z");
});

test("brief 143: fixes and part swaps are their own events, and the timeline filters by kind", () => {
  const h = buildHistory({
    machineId: "m1",
    incidents: [{ id: "i1", title: "Cap jam", status: "resolved", started_at: "2026-12-07T08:00:00Z", fault_code: null, resolved_at: "2026-12-07T09:00:00Z", fix_text: "Cleared starwheel" },
      { id: "i2", title: "No fix text", status: "resolved", started_at: "2026-12-02T08:00:00Z", fault_code: null, resolved_at: "2026-12-02T09:00:00Z", fix_text: null }],
    workOrders: [{ id: "w1", external_id: "WO-9", opened_at: "2026-12-05T08:00:00Z", description: "Replaced bridge", downtime_minutes: 30, is_failure: true, part_ref: "1756-ENBT" }],
  });
  assert.deepEqual(h.map((e) => `${e.kind}:${e.title}`), ["fix:Cleared starwheel", "incident:Cap jam", "part_swap:Replaced bridge", "incident:No fix text"]);
  assert.equal(h[0].href, "/incidents/i1");
  assert.equal(h[2].detail, "Part 1756-ENBT · WO WO-9 · failure · 30 min down");
  assert.deepEqual(filterHistory(h, new Set(["part_swap"] as const)).map((e) => e.title), ["Replaced bridge"]);
  assert.equal(filterHistory(h, new Set()).length, 4, "no chip chosen: everything");
  assert.equal(countByKind(h).incident, 2);
  assert.equal(countByKind(h).plc_change, 0);
  assert.equal(KIND_LABEL.incident, "Stop");
});
