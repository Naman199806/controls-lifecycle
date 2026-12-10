import assert from "node:assert/strict";
import { test } from "node:test";
import { DEMO_PM_AUDIT, DEMO_PM_AUDIT_SUMMARY } from "./demo-data";
import { KIND_LABEL, auditTiles, completionText, evidenceHref, forMachine, pct } from "./logic";
import type { PmAuditMachine } from "./types";

const machines = DEMO_PM_AUDIT.audit.machines;
const byName = (n: string) => machines.find((m) => m.machine_name === n) as PmAuditMachine;

test("demo line: every rule raises one flag, the most serious machine first, ids in table order", () => {
  const kinds = machines.flatMap((m) => m.flags.map((f) => f.kind)).sort();
  assert.deepEqual(kinds, ["failure_despite_pm", "longer_than_oem", "low_completion", "never_finds"]);
  assert.equal(machines[0].flags[0].kind, "failure_despite_pm");
  assert.deepEqual(machines.flatMap((m) => m.flags.map((f) => f.id)), ["F1", "F2", "F3", "F4"]);
  for (const m of machines) for (const f of m.flags) assert.ok(f.evidence.length > 0 && f.rule_id.startsWith("PMA-"));
});

test("manual pages are cited and tasks no manual states say so", () => {
  const robot = byName("Palletizing robot");
  const longer = robot.flags.find((f) => f.kind === "longer_than_oem");
  const page = longer?.evidence.find((e) => e.kind === "manual_page");
  assert.equal(page?.page, 42);
  assert.ok(robot.oem_checks.some((c) => c.message === "OEM interval not found"));
});

test("completion text and percentages", () => {
  assert.equal(pct(null), "—");
  assert.equal(pct(0.333), "33%");
  assert.equal(completionText(byName("Cap press")), "33% · 1 of 3");
  const none: PmAuditMachine = { ...byName("Cap press"), completion_pct: null, completion: [] };
  assert.equal(completionText(none), "No PM due in 90 days");
});

test("evidence links: incidents and manuals open, work orders stay text", () => {
  assert.equal(evidenceHref({ kind: "stop", ref: "abc", source: "incident", label: "x" }, "m1"), "/incidents/abc");
  assert.equal(evidenceHref({ kind: "stop", ref: "abc", source: "work_order", label: "x" }, "m1"), null);
  assert.equal(evidenceHref({ kind: "manual_page", ref: "d#p2", document_id: "d", page: 2, label: "x" }, "m 1"), "/machines/m%201/manuals");
  assert.equal(evidenceHref({ kind: "pm_done", ref: "WO-1", label: "x" }, "m1"), null);
});

test("tiles and machine filter", () => {
  const tiles = auditTiles(DEMO_PM_AUDIT);
  assert.equal(tiles[0].value, "3 of 3");
  assert.equal(tiles[1].tone, "danger");
  const one = forMachine(DEMO_PM_AUDIT, "mach-press");
  assert.deepEqual(one.audit.machines.map((m) => m.machine_id), ["mach-press"]);
  assert.equal(forMachine(DEMO_PM_AUDIT).audit.machines.length, 3);
  assert.equal(KIND_LABEL.never_finds, "Never finds anything");
});

test("demo summary cites real flag ids and is labelled as AI", () => {
  const ids = new Set(machines.flatMap((m) => m.flags.map((f) => f.id)));
  assert.ok(DEMO_PM_AUDIT_SUMMARY.cites.length > 0 && DEMO_PM_AUDIT_SUMMARY.cites.every((c) => ids.has(c.id)));
  assert.match(DEMO_PM_AUDIT_SUMMARY.label, /^AI suggestion · needs review/);
});
