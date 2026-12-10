import { test } from "node:test";
import assert from "node:assert/strict";
import { stopsPerDay } from "./stops";
import type { Incident } from "../incidents/types";
import type { WorkOrder } from "../work-orders/types";

const wo = (opened_at: string, x: Partial<WorkOrder> = {}) => ({ opened_at, is_failure: true, type: "corrective", downtime_minutes: 30, ...x } as WorkOrder);
const inc = (started_at: string, resolved_at: string | null = null) => ({ started_at, resolved_at, closed_at: null } as Incident);

test("30 days of stops, one bucket per UTC day, today last", () => {
  const s = stopsPerDay({ workOrders: [wo("2026-12-10T08:00:00Z"), wo("2026-12-10T15:00:00Z", { downtime_minutes: 12.4 }), wo("2026-11-11T01:00:00Z")] }, "2026-12-10T20:00:00Z");
  assert.equal(s.days.length, 30);
  assert.equal(s.since, "2026-11-11");
  assert.equal(s.until, "2026-12-10");
  assert.deepEqual(s.days.at(-1), { day: "2026-12-10", stops: 2, minutes: 42 });
  assert.equal(s.days[0].stops, 1);
  assert.equal(s.stops, 3);
  assert.equal(s.minutes, 72);
});

test("preventive work and anything outside the window is not a stop; bad dates are dropped", () => {
  const s = stopsPerDay({ workOrders: [wo("2026-12-09T00:00:00Z", { is_failure: false, type: "preventive" }), wo("2026-11-10T23:00:00Z"), wo("nope")] }, "2026-12-10");
  assert.equal(s.stops, 0);
});

test("an incident logged within an hour of a failure work order is the same stop", () => {
  const s = stopsPerDay({
    workOrders: [wo("2026-12-09T06:30:00Z")],
    incidents: [inc("2026-12-09T06:00:00Z", "2026-12-09T07:00:00Z"), inc("2026-12-08T10:00:00Z", "2026-12-08T10:45:00Z"), inc("2026-12-07T10:00:00Z")],
  }, "2026-12-10");
  assert.equal(s.stops, 3);
  assert.deepEqual(s.days.find((d) => d.day === "2026-12-08"), { day: "2026-12-08", stops: 1, minutes: 45 });
  assert.deepEqual(s.days.find((d) => d.day === "2026-12-07"), { day: "2026-12-07", stops: 1, minutes: 0 }, "still open: no minutes yet");
});
