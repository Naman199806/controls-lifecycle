/** Synthetic sample for the demo line (no API configured), labelled as sample data on screen. Three shifts: one inside
 *  the limits although its parts cancel, one outside with something left unexplained, one without the plant's number. */
import type { AddsUp, LiveCheck, LiveMetric, LiveShift } from "./live-types";

const LIVE = "live connection · Sample PLC";
const EXPORT = "export: sample-counts.csv row 2";
const LOG = "export: stop log sample-stops.csv";

type Part = [string, number];
function m(metric: string, ours: number | null, theirs: number | null, parts: Part[] = [], limit: number | null = null, source = EXPORT): LiveMetric {
  const difference = ours == null || theirs == null ? null : Math.round((ours - theirs) * 10) / 10;
  const left = difference == null ? null : Math.round((difference - parts.reduce((a, [, x]) => a + x, 0)) * 10) / 10;
  return {
    metric, ours, theirs, difference, not_explained: left, limit,
    ours_source: ours == null ? null : LIVE, theirs_source: theirs == null ? null : source,
    parts: parts.map(([cause, amount]) => ({ cause, amount, minutes: null })),
    parts_cancel: difference === 0 && parts.length > 1,
    inside: difference == null || limit == null ? null : Math.abs(difference) <= limit,
  };
}

const stop = (start: string, minutes: number, reason: string) => ({
  start, end: new Date(Date.parse(start) + minutes * 60_000).toISOString(), minutes, reason,
});

function shift(day: string, name: string, hour: string, over: Partial<LiveShift> & Pick<LiveShift, "status" | "metrics">): LiveShift {
  const start = `${day}T${hour}:00:00Z`;
  return {
    key: start, label: `${day} ${name}`, start, end: new Date(Date.parse(start) + 8 * 3600_000).toISOString(),
    their_start: null, their_end: null, not_compared_reason: null, unread_minutes: 0, unexplained_stops: [], notes: [], ...over,
  };
}

export function sampleLiveCheck(lineId: string, lineName: string): LiveCheck {
  const inside = shift("2026-12-01", "A", "06", {
    status: "inside",
    metrics: [
      m("good", 812, 812, [], 10), m("rejects", 9, 9),
      m("downtime_minutes", 46, 46, [["planned", -18], ["only_ours", 18]], 5, LOG), m("stops", 4, 4, [], null, LOG),
      m("availability", 90.4, 90.4, [], 2), m("oee", 84.6, 84.2, [], 2),
    ],
    unexplained_stops: [{ ours: stop("2026-12-01T09:12:00Z", 18, "Infeed jam"), theirs: null, minutes: 18 }],
    notes: [{ metric: "downtime_minutes", stance: "right", reason: "The jam was cleared by the operator and not logged.", name: "Sample supervisor", at: "2026-12-01T15:00:00Z" }],
  });
  const outside = shift("2026-12-01", "B", "14", {
    status: "outside", unread_minutes: 12,
    parts_not_read: { good: 40, reject: 0, at_least: false, across: [],
      stretches: [{ start: "2026-12-01T17:00:00Z", end: "2026-12-01T17:12:00Z", good: 40, reject: 0, at_least: false }] },
    their_start: "2026-12-01T14:30:00Z", their_end: "2026-12-01T22:30:00Z",
    metrics: [
      m("good", 804, 789, [["shift_start", 21]], 10), m("rejects", 14, 12, [["shift_start", 1]]),
      m("downtime_minutes", 58, 51, [["short_stops", 6], ["time_not_read", -6]], 5, LOG), m("stops", 7, 5, [["short_stops", 3], ["time_not_read", -1]], null, LOG),
      m("availability", 87.6, 89.4, [["time_not_read", 0.2], ["short_stops", -1.3]], 2), m("oee", 79.6, 83.1, [["shift_start", 2.2], ["time_not_read", -4.1]], 2),
    ],
    unexplained_stops: [{ ours: stop("2026-12-01T17:40:00Z", 31, "Capper fault"), theirs: stop("2026-12-01T17:41:00Z", 24, "Capper"), minutes: 7 }],
  });
  const missing = shift("2026-12-02", "A", "06", {
    status: "not_compared", not_compared_reason: "no_plant_number",
    metrics: [m("good", 790, null), m("rejects", 11, null), m("downtime_minutes", 37, null), m("stops", 3, null), m("availability", 92.3, null), m("oee", 82.3, null)],
  });
  return {
    line: { id: lineId, name: lineName }, window: { start: "2026-11-30T00:00:00Z", end: "2026-12-03T00:00:00Z" }, time_zone: "UTC",
    shifts: [missing, outside, inside],
    summary: { shifts: 3, compared: 2, inside: 1, outside: 1, not_compared: 1, no_limits: 0, not_compared_reasons: { no_plant_number: 1 }, causes: {}, not_explained: {} },
    limits: { values: { good: 10, downtime_minutes: 5, availability: 2, oee: 2 }, agreed_by: "Sample plant manager", at: "2026-11-24T09:00:00Z" },
    earlier_limits: [{ values: { good: 5, oee: 1 }, agreed_by: "Sample plant manager", at: "2026-11-10T09:00:00Z" }],
    limits_agreed_after_start: false,
    method: { values: { planned_counted_as_downtime: false, short_stop_minutes: 3, count_machine_id: null }, agreed_by: "Sample plant manager", at: "2026-11-24T09:00:00Z" },
    count_machine_id: "sample-filler", count_machines: [{ id: "sample-filler", name: "Filler" }], has_pilot: true, missing: [],
  };
}

/** "Does it add up" for a sample shift: a shift with time not read shows the parts that passed in it. */
export function sampleAddsUp(machineId: string, shift: LiveShift): AddsUp {
  const ours = shift.metrics.find((x) => x.metric === "good")?.ours ?? 0;
  const missed = shift.parts_not_read?.good ?? 0;
  // the sample shift with nothing missed rolls its 16-bit counter over, the other one only climbs
  const from = missed ? 12_200 : 32_400, to = missed ? from + ours : from + ours - 32_768;
  const difference = to - from;
  const gap = new Date(Date.parse(shift.start) + 3 * 3600_000);
  return {
    machine_id: machineId, machine_name: "Filler", start: shift.start, end: shift.end, time_zone: "UTC",
    status: missed ? "adds_up" : "explained", cannot_say: null, parts: ours - missed, parts_not_read: missed,
    parts_not_read_at_least: false, difference,
    counter_start: { at: shift.start, value: from }, counter_end: { at: shift.end, value: to },
    reasons: missed ? [] : [{
      kind: "wrap", start: new Date(gap.getTime() - 60_000).toISOString(), end: gap.toISOString(),
      before: 32_750, after: 12, gave: 30, limit: 32_767, parts: 30 - (12 - 32_750),
    }],
  };
}
