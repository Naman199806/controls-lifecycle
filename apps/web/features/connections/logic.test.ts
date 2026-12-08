import { test } from "node:test";
import assert from "node:assert/strict";
import {
  HEALTH_TEXT, KINDS, ROLES, STATE_TEXT, STEPS, agoText, currentStep, draftRows, formatMinutes, formatPct, labelProblem,
  mapBody, mapProblems, timeline, type MapRow,
} from "./logic";
import { mockStore } from "./mock";
import type { BrowseResult } from "./types";

const browse: BrowseResult = {
  items: [
    { address: "ns=2;s=F.State", name: "Filler/State" }, { address: "ns=2;s=F.Good", name: "Filler/GoodCount" },
    { address: "ns=2;s=Temp", name: "Ambient/Temp" },
  ],
  suggestions: [
    { address: "ns=2;s=F.State", name: "Filler/State", role: "run_state", machine_id: "m1", machine_name: "Filler", why: "name has 'state'", confirmed: false },
    { address: "ns=2;s=F.Good", name: "Filler/GoodCount", role: "good_count", machine_id: "m1", machine_name: "Filler", why: "name has 'good'", confirmed: false },
  ],
  machines: [{ id: "m1", name: "Filler" }],
};

test("every source kind and role has a label; five wizard steps", () => {
  assert.equal(KINDS.length, 7);
  assert.ok(KINDS.every((k) => k.label && k.hint));
  assert.deepEqual(ROLES.map((r) => r.role), ["run_state", "good_count", "reject_count", "fault_code", "speed"]);
  assert.equal(STEPS.length, 5);
});

test("the wizard opens at the step the connection has reached", () => {
  assert.equal(currentStep({ status: "draft" }), 1);
  assert.equal(currentStep({ status: "tested" }), 2);
  assert.equal(currentStep({ status: "mapped" }), 3);
  assert.equal(currentStep({ status: "on" }), 4);
});

test("endpoint labels never carry secrets", () => {
  assert.equal(labelProblem("Line 1 KepServer"), null);
  assert.match(labelProblem("opc.tcp://admin:pw@10.0.0.5:4840") ?? "", /password or token/);
  assert.match(labelProblem("server=x;Password=y") ?? "", /password or token/);
  assert.ok(labelProblem("  "));
});

test("suggestions prefill the map but are not confirmed; saved rows win", () => {
  const rows = draftRows(browse, []);
  assert.deepEqual(rows.map((r) => [r.address, r.role, r.confirmed, r.suggested]), [
    ["ns=2;s=F.Good", "good_count", false, true], ["ns=2;s=F.State", "run_state", false, true],
    ["ns=2;s=Temp", "", false, false]]);
  const saved = draftRows(browse, [{ address: "ns=2;s=F.Good", machine_id: "m1", role: "good_count", params: { ideal_cycle_seconds: 2 } }]);
  const good = saved.find((r) => r.address === "ns=2;s=F.Good")!;
  assert.equal(good.confirmed, true);
  assert.equal(good.ideal_cycle_seconds, "2");
});

test("map problems: nothing confirmed, missing ideal cycle, a role twice", () => {
  const rows = draftRows(browse, []);
  assert.deepEqual(mapProblems(rows), ["Confirm at least one signal."]);
  const confirmed: MapRow[] = rows.map((r) => ({ ...r, confirmed: r.suggested }));
  assert.match(mapProblems(confirmed)[0], /ideal cycle time/);
  confirmed[0].ideal_cycle_seconds = "2";
  assert.deepEqual(mapProblems(confirmed), []);
  const twice = [...confirmed, { ...confirmed[1], address: "x", name: "Other state" }];
  assert.match(mapProblems(twice).join(" "), /already has a run state/);
  assert.deepEqual(mapBody(confirmed).items.map((i) => [i.role, i.params]), [
    ["good_count", { ideal_cycle_seconds: 2 }], ["run_state", {}]]);
});

test("formatting", () => {
  assert.equal(formatPct(0.4333), "43.3%");
  assert.equal(formatPct(null), "n/a");
  assert.equal(formatMinutes(0.5), "30 s");
  assert.equal(formatMinutes(10), "10 min");
  assert.equal(formatMinutes(150), "2.5 h");
  const now = Date.parse("2026-12-01T08:00:00Z");
  assert.equal(agoText("2026-12-01T07:59:30Z", now), "30 s ago");
  assert.equal(agoText(null, now), "never");
  assert.ok(HEALTH_TEXT.down.label.includes("down"));
  assert.equal(new Set(Object.values(STATE_TEXT).map((s) => s.glyph)).size, 4);   // not colour alone
});

test("timeline segments are clipped to the window", () => {
  const segs = timeline([
    { machine_id: "m1", start: "2026-12-01T05:50:00Z", end: "2026-12-01T06:30:00Z", state: "running" },
    { machine_id: "m1", start: "2026-12-01T06:30:00Z", end: "2026-12-01T06:40:00Z", state: "faulted" },
  ], "2026-12-01T06:00:00Z", "2026-12-01T07:00:00Z").get("m1")!;
  assert.equal(segs[0].left, 0);
  assert.equal(Math.round(segs[0].width), 50);
  assert.ok(Math.abs(segs[1].left - 50) < 1e-9 && Math.abs(segs[1].width - 100 / 6) < 1e-9);
});

test("offline mock walks the wizard end to end", async () => {
  const m = mockStore();
  const c = m.create({ line_id: "line-a1", kind: "opcua", endpoint_label: "Line 1 KepServer" }, "Filler line 1");
  assert.equal(c.status, "draft");
  m.test(c.id);
  assert.equal(m.get(c.id).status, "tested");
  const b = m.browse(c.id, [{ id: "mach-filler", name: "Filler PLC cell" }]);
  assert.ok(b.suggestions.length >= 3);
  const rows = draftRows(b, []).map((r) => ({ ...r, confirmed: r.suggested, ideal_cycle_seconds: "2" }));
  m.putMap(c.id, mapBody(rows).items);
  assert.equal(m.get(c.id).status, "mapped");
  const p = m.preview(c.id);
  assert.ok(p.events.some((e) => e.state === "faulted" && e.reason_code));
  assert.equal(m.setStatus(c.id, true).status, "on");
  assert.equal(m.health(c.id).status, "ok");
});
