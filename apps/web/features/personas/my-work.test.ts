import { test } from "node:test";
import assert from "node:assert/strict";
import type { Incident } from "../incidents/types";
import { faultCodeHref, machineFromScan, onMyLines, partLookupHref, sortIncidents } from "./my-work";

const inc = (o: Partial<Incident>): Incident => ({
  id: "i", title: "t", status: "open", severity: 2, severity_label: "", fault_code: null, machine_id: null, machine_name: null,
  line_id: "l1", line_name: null, started_at: "2026-12-08T08:00:00Z", resolved_at: null, closed_at: null, downtime_event_id: null,
  opened_by: null, owner_id: null, summary: null, fix_text: null, created_at: "", updated_at: "", href: "", links: {} as Incident["links"], ...o,
});

test("incidents: assigned to me first, then open, then severity, then oldest", () => {
  const got = sortIncidents([
    inc({ id: "monitor", status: "monitoring", severity: 5 }),
    inc({ id: "old", started_at: "2026-12-01T00:00:00Z" }),
    inc({ id: "severe", severity: 4 }),
    inc({ id: "mine", owner_id: "me", status: "monitoring" }),
  ], "me");
  assert.deepEqual(got.map((i) => i.id), ["mine", "severe", "old", "monitor"]);
  assert.deepEqual(sortIncidents([inc({ id: "a", owner_id: null })], null).map((i) => i.id), ["a"]);
});

test("incidents on my lines, by line or by machine", () => {
  const got = onMyLines([inc({ id: "a", line_id: "l1" }), inc({ id: "b", line_id: null, machine_id: "m2" }), inc({ id: "c", line_id: "l9" })],
    new Set(["l1"]), new Set(["m2"]));
  assert.deepEqual(got.map((i) => i.id), ["a", "b"]);
});

test("scan or type a machine", () => {
  const ms = [{ id: "mach-press", name: "Cap press" }, { id: "mach-filler", name: "Filler PLC cell" }];
  assert.equal(machineFromScan("https://app.example/machines/mach-press?x=1", ms), "mach-press");
  assert.equal(machineFromScan("https://app.example/hmi/mach%20x", ms), "mach x");
  assert.equal(machineFromScan("mach-filler", ms), "mach-filler");
  assert.equal(machineFromScan("  cap-press ", ms), "mach-press");
  assert.equal(machineFromScan("nothing", ms), null);
  assert.equal(machineFromScan("   ", ms), null);
});

test("fault code and part lookup links", () => {
  assert.equal(faultCodeHref("mach-press", " E-415 "), "/machines/mach-press/troubleshoot?code=E-415");
  assert.equal(partLookupHref("22F-D013N104"), "/spares?catalog=22F-D013N104");
});
