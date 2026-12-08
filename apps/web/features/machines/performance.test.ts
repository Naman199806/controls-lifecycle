import { test } from "node:test";
import assert from "node:assert/strict";
import { DEMO_LINE_KPIS } from "../kpis/demo-data";
import { machinePerformance } from "./performance";

test("machine performance is the line report narrowed to one machine (no new calculation)", () => {
  const p = machinePerformance(DEMO_LINE_KPIS, "mach-filler", "Filler PLC cell");
  assert.ok(p.reasons.length > 0 && p.reasons.every((r) => r.machine_id === "mach-filler"));
  const shares = p.reasons.reduce((n, r) => n + r.share, 0);
  assert.ok(Math.abs(shares - 1) < 1e-9, "reason shares re-based on this machine's minutes");
  assert.ok(p.reasons.every((r, i) => i === 0 || p.reasons[i - 1].minutes >= r.minutes), "most minutes first");
  assert.equal(p.reliability?.machine_id, "mach-filler");
  assert.ok(p.downtimeMinutes > 0 && p.lineShare != null && p.lineShare > 0 && p.lineShare <= 1);
});

test("a machine with no data gets empty results, not a crash", () => {
  const p = machinePerformance(DEMO_LINE_KPIS, "nope");
  assert.deepEqual([p.oee, p.reliability, p.reasons.length, p.downtimeMinutes], [null, null, 0, 0]);
});
