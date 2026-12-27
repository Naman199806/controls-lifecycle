import { test } from "node:test";
import assert from "node:assert/strict";
import {
  HEALTH_TEXT, KINDS, ROLES, STATE_TEXT, STATUS_TEXT, STEPS, agoText, currentStep, draftRows, labelProblem, setupCommand, statusBadge,
  mapBody, mapProblems, timeline, waitingNodes, type MapRow,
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
  assert.equal(KINDS.length, 8);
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

// ---- Brief 275 ----
import {
  applyPatterns, diagnosticBundle, diagnosticFilename, filterRows, compileGlob, redactDeep, staleReason, type PatternRule,
} from "./logic";
import type { Connection, Health } from "./types";

const row = (name: string, extra: Partial<MapRow> = {}): MapRow => ({
  address: `ns=2;s=${name.replace(/\//g, ".")}`, name, machine_id: "", role: "", ideal_cycle_seconds: "", confirmed: false, suggested: false, why: null, ...extra,
});
const MACHINES = [{ id: "mf", name: "Filler" }, { id: "mc", name: "Capper" }];
const ROWS = ["Line1/Filler/State", "Line1/Filler/GoodCount", "Line1/Filler/Temperature", "Line1/Capper/State", "Line1/Capper/GoodCount"].map((n) => row(n));

test("a name pattern maps every machine at once and says how many it matched", () => {
  const rules: PatternRule[] = [{ pattern: "**/State", role: "run_state" }, { pattern: "**/GoodCount", role: "good_count" }];
  const r = applyPatterns(ROWS, rules, MACHINES, "");
  assert.equal(r.matched, 4);
  assert.deepEqual(r.problems, []);
  const by = Object.fromEntries(r.rows.map((x) => [x.name, x]));
  assert.equal(by["Line1/Filler/State"].machine_id, "mf");
  assert.equal(by["Line1/Capper/GoodCount"].machine_id, "mc");
  assert.equal(by["Line1/Filler/Temperature"].confirmed, false);
  assert.equal(by["Line1/Filler/State"].confirmed, true);
});

test("a machine never gets the same role twice, and an unknown folder uses the picked machine or says why not", () => {
  const dup = [...ROWS, row("Line1/Filler/StateOld")];
  const r = applyPatterns(dup, [{ pattern: "Line1/Filler/State*", role: "run_state" }], MACHINES, "");
  assert.equal(r.matched, 1);
  assert.match(r.problems[0], /already has run state/);
  const unknown = applyPatterns([row("Zone9/Mixer/State")], [{ pattern: "**/State", role: "run_state" }], MACHINES, "");
  assert.equal(unknown.matched, 0);
  assert.match(unknown.problems[0], /no machine/i);
  assert.equal(applyPatterns([row("Zone9/Mixer/State")], [{ pattern: "**/State", role: "run_state" }], MACHINES, "mf").matched, 1);
});

test("patterns are case-insensitive globs, * stays in one folder, regex characters are literal, bad input is refused", () => {
  assert.ok(compileGlob("line1/filler/STATE")!.test("Line1/Filler/State"));
  assert.ok(!compileGlob("*/State")!.test("Line1/Filler/State"));
  assert.ok(compileGlob("**/State")!.test("Line1/Filler/State"));
  assert.ok(compileGlob("a?c")!.test("abc"));
  assert.ok(!compileGlob("(a+)+$")!.test("aaaa"));
  assert.ok(compileGlob("(a+)+$")!.test("(a+)+$"));
  assert.equal(compileGlob(""), null);
  assert.equal(compileGlob("x".repeat(201)), null);
  const bad = applyPatterns(ROWS, [{ pattern: "", role: "run_state" }], MACHINES, "");
  assert.equal(bad.matched, 0);
  assert.match(bad.problems[0], /not a usable pattern/);
  const t0 = Date.now();
  assert.equal(compileGlob("a*".repeat(60) + "b")!.test("a".repeat(400)), false);
  assert.ok(Date.now() - t0 < 1000, "a hostile pattern still finishes quickly");
  assert.ok(Date.now() - t0 < 1000, "the most wildcards we allow still finish quickly");
});

test("the search box needs every word, in the name or the address", () => {
  assert.equal(filterRows(ROWS, "capper state").length, 1);
  assert.equal(filterRows(ROWS, "").length, ROWS.length);
  assert.equal(filterRows(ROWS, "s=Line1.Filler").length, 3);
});

const NOW = Date.parse("2026-12-18T12:00:00Z");
const ago = (s: number) => new Date(NOW - s * 1000).toISOString();
const sig = (o: Partial<Health["signals"][number]> = {}) => ({ address: "a", role: "run_state", machine_name: "Filler", last_value: "1", last_seen: ago(1800), stale: true, ...o });
const health = (o: Partial<Health> = {}): Health => ({ status: "degraded", collector: "up", last_seen: ago(10), stale: ["a"], gaps: [], clock_drift_seconds: 0.4, buffered: 0, warnings: [], alert: null, signals: [], ...o });

test("every stale reason is a sentence with a fix, most basic cause first", () => {
  const cases: [Health["signals"][number], Health, string | null][] = [
    [sig({ stale: false }), health(), null],
    [sig(), health({ collector: null, last_seen: null }), "collector_silent"],
    [sig(), health({ last_seen: ago(7200) }), "collector_silent"],
    [sig(), health({ status: "down" }), "server_unreachable"],
    [sig({ status: "BadNodeIdUnknown" }), health(), "tag_missing"],
    [sig({ status: "BadUserAccessDenied" }), health(), "no_access"],
    [sig({ status: "BadSensorFailure" }), health(), "bad_quality"],
    [sig(), health({ clock_drift_seconds: -180 }), "clock_skew"],
    [sig({ last_seen: null }), health(), "never_seen"],
    [sig(), health({ buffered: 40 }), "uploading_backlog"],
    [sig(), health(), "no_change"],
  ];
  for (const [s, h, code] of cases) {
    const r = staleReason(s, h, NOW);
    assert.equal(r?.code ?? null, code);
    if (r) { assert.match(r.text, /\.$/); assert.ok(r.fix.length > 10); }
  }
  assert.match(staleReason(sig(), health({ clock_drift_seconds: -180 }), NOW)!.text, /3 minutes behind/);
});

const CONN: Connection = {
  id: "conn-1", line_id: "l1", line_name: "Line 1", kind: "opcua", endpoint_label: "Line 1 server", status: "on", last_seen: ago(5), health: {},
  automation: { open_incident_on_fault: false }, mapped: 3, browsed: 9, created_at: ago(9999),
  collector_config: 'api_key_env = "COLLECTOR_API_KEY"\npassword_env = "OPCUA_PASSWORD"\npassword = "hunter2-plant-pass"\nendpoint = "opc.tcp://reader:hunter2-plant-pass@10.0.0.5:4840"',
};

test("the diagnostic bundle carries the stale reason and not one secret", () => {
  const h = health({ signals: [sig()] });
  const b = diagnosticBundle(CONN, h, [{ kind: "reconnected", detail: { token: "tok_live_9f8a7b6c5d4e3f2a1b0c", note: "Bearer abcdefghijklmnop12345" }, at: ago(60) }], NOW);
  const text = JSON.stringify(b);
  for (const s of ["hunter2-plant-pass", "tok_live_9f8a7b6c5d4e3f2a1b0c", "abcdefghijklmnop12345"]) assert.ok(!text.includes(s), s);
  assert.match(text, /OPCUA_PASSWORD/);                                   // the NAME of the env var is not a secret
  assert.equal((b.signals as { reason: string }[])[0].reason, staleReason(sig(), h, NOW)!.text);
  assert.equal((b.signals as { age: string }[])[0].age, "30 min ago");
});

test("redactDeep blanks secret-named fields but keeps empty ones and plain values", () => {
  assert.deepEqual(redactDeep({ password: "x", token: null, apiKey: "k", ok: 1, nested: [{ client_secret: "s", name: "n" }] }),
    { password: "[removed]", token: null, apiKey: "[removed]", ok: 1, nested: [{ client_secret: "[removed]", name: "n" }] });
});

test("the diagnostic file name is safe and carries the time", () => {
  assert.equal(diagnosticFilename({ id: "conn-1/../x" }, NOW), "connection-conn-1x-202612181200.json");
});

test("offline mock: a stale signal with a reason is available to show", () => {
  const m = mockStore(() => NOW);
  const c = m.create({ line_id: "l", kind: "opcua", endpoint_label: "x" }, "L");
  m.test(c.id);
  const items = m.browse(c.id, MACHINES).items.map((i) => ({ address: i.address, machine_id: "mf", role: "run_state" as const, params: {} }));
  m.putMap(c.id, items.slice(0, 2));
  m.setStatus(c.id, true);
  const h = m.health(c.id);
  assert.equal(h.signals.length, 2);
});

test("brief 334: a connection waits for its password until the plant PC has it", () => {
  for (const waiting_for of ["setup", "password"]) {
    assert.deepEqual(statusBadge({ status: "draft", health: { collector: "waiting", waiting_for } }),
      { label: "Waiting for its password on the plant PC", tone: "accent" });
  }
  assert.deepEqual(statusBadge({ status: "on", health: { collector: "up" } }), STATUS_TEXT.on);
});

test("brief 334: the exact command to type on the plant PC", () => {
  assert.equal(setupCommand("0192e0aa"), '& "$env:ProgramFiles\\ControlsLifecycle\\Collector\\collector.exe" connection set 0192e0aa');
});

test("waiting nodes are named, or said to be silent, only for MQTT (brief 358)", () => {
  const c = (o: object) => ({ kind: "mqtt" as const, health: {}, browsed: 3, status: "tested" as const, ...o });
  assert.deepEqual(waitingNodes(c({ health: { waiting_nodes: ["G/N1"] } })), ["G/N1"]);
  assert.deepEqual(waitingNodes(c({ browsed: 0 })), []);
  assert.equal(waitingNodes(c({})), null);
  assert.equal(waitingNodes(c({ browsed: 0, status: "draft" })), null);
  assert.equal(waitingNodes(c({ kind: "opcua", browsed: 0 })), null);
});
