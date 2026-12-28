/**
 * Demo mode (no API configured): a small in-browser stop log so the floor screens and the coverage number work end to
 * end. Sample data, labelled as such on screen. The real rules live in the API (stop_reasons_rules.py).
 */
import type { StopCoverage, StopMergeOut, StopQueue, StopQueueItem, StopReasonChoice, StopReasonItemResult, StopReasonIn, StopSplitOut } from "./types";

const KEY = "cl.mock-stop-reasons.v1";
const TREE: StopReasonChoice[] = [
  { id: "jam_infeed", label: "Jam at infeed", path: "Breakdown › Filler › Jam at infeed", big_loss: "breakdowns" },
  { id: "motor_trip", label: "Motor tripped", path: "Breakdown › Drive › Motor tripped", big_loss: "breakdowns" },
  { id: "sensor_fault", label: "Sensor fault", path: "Breakdown › Sensors › Sensor fault", big_loss: "breakdowns" },
  { id: "changeover", label: "Format changeover", path: "Setup and changeover › Format changeover", big_loss: "setup_changeover" },
  { id: "label_empty", label: "Label roll empty", path: "Minor stop › Labeller › Label roll empty", big_loss: "minor_stops" },
  { id: "no_product", label: "Waiting for product", path: "Minor stop › Upstream › Waiting for product", big_loss: "minor_stops" },
  { id: "blocked_out", label: "Blocked downstream", path: "Minor stop › Downstream › Blocked downstream", big_loss: "minor_stops" },
  { id: "running_slow", label: "Running slow", path: "Speed loss › Running slow", big_loss: "speed_loss" },
];
const FAULT_MAP: Record<string, string> = { F21: "jam_infeed" };

interface MockStop { id: string; ago: number; dur: number | null; fault: string | null; reasons: Record<number, { id: string; label: string }>; split_at: string | null; machine_id: string; unread?: boolean }
interface Db { at: number; stops: MockStop[]; used: string[]; seen: string[] }

let mem: Db | null = null;
function load(): Db {
  if (mem) return mem;
  try { const raw = typeof window !== "undefined" ? window.localStorage.getItem(KEY) : null; if (raw) return (mem = JSON.parse(raw) as Db); } catch { /* start fresh */ }
  const stops: MockStop[] = [
    { id: "s-1", ago: 40, dur: 14, fault: "F21", reasons: {}, split_at: null, machine_id: "*" },
    { id: "s-2", ago: 95, dur: 4, fault: null, reasons: {}, split_at: null, machine_id: "*", unread: true },
    { id: "s-3", ago: 110, dur: 3, fault: null, reasons: {}, split_at: null, machine_id: "*" },
    { id: "s-4", ago: 200, dur: 25, fault: "F7", reasons: { 0: { id: "label_empty", label: "Label roll empty" } }, split_at: null, machine_id: "*" },
    { id: "s-5", ago: 260, dur: 6, fault: "F7", reasons: {}, split_at: null, machine_id: "*" },
  ];
  return (mem = { at: Date.now(), stops, used: ["label_empty", "label_empty", "jam_infeed"], seen: [] });
}
function save() { try { window.localStorage.setItem(KEY, JSON.stringify(mem)); } catch { /* memory only */ } }
const when = (db: Db, ago: number) => new Date(db.at - ago * 60000).toISOString();

function items(db: Db, machineId: string, machineName: string): StopQueueItem[] {
  const out: StopQueueItem[] = [];
  for (const s of db.stops) {
    const start = when(db, s.ago);
    const parts: [number, string, string | null][] = s.dur == null ? [[0, start, null]]
      : s.split_at ? [[0, start, s.split_at], [1, s.split_at, when(db, s.ago - s.dur)]] : [[0, start, when(db, s.ago - s.dur)]];
    for (const [seg, a, b] of parts) {
      if (s.reasons[seg]) continue;
      const mins = b == null ? null : Math.round((Date.parse(b) - Date.parse(a)) / 600) / 100;
      const mapped = s.fault && FAULT_MAP[s.fault];
      const prev = !mapped && s.fault ? db.stops.find((p) => p.fault === s.fault && p.reasons[0] && p.ago > s.ago) : undefined;
      const reason = mapped ? TREE.find((r) => r.id === mapped) : prev ? TREE.find((r) => r.id === prev.reasons[0].id) : undefined;
      out.push({
        stop_id: s.id, segment: seg as 0 | 1, machine_id: machineId, machine_name: machineName, started_at: a, ended_at: b, minutes: mins, running: b == null,
        fault_code: s.fault, ask_now: mins != null && mins > 10, split: !!s.split_at, not_read_after: !!s.unread && seg === parts.length - 1,
        suggestion: reason && s.fault ? { reason_id: reason.id, text: `Suggested: ${reason.label} (fault ${s.fault})`, rule: mapped ? "fault_map" : "same_as_last_stop",
          basis: mapped ? `Fault ${s.fault} is mapped to this reason in the plant's fault map.` : `The last stop with fault ${s.fault} on this machine, within 60 minutes, was given this reason.` } : null,
      });
    }
  }
  return out.sort((a, b) => Date.parse(b.started_at) - Date.parse(a.started_at));
}

export const mockQueue = (machineId: string | null, lineId: string, machineName: string): StopQueue => {
  const db = load();
  const top = [...new Set(db.used)].sort((a, b) => db.used.filter((x) => x === b).length - db.used.filter((x) => x === a).length).slice(0, 6);
  const tiles = [...top.map((id) => TREE.find((r) => r.id === id)!), ...TREE.filter((r) => !top.includes(r.id))].slice(0, 6);
  return { machine_id: machineId, line_id: lineId, threshold_minutes: 10, sample_tree: true, tiles, reasons: TREE, stops: items(db, machineId ?? "sample-machine", machineName), waiting_elsewhere: 0 };
};

export function mockSync(list: StopReasonIn[]): StopReasonItemResult[] {
  const db = load();
  const res = list.map((x): StopReasonItemResult => {
    if (db.seen.includes(x.client_id)) return { client_id: x.client_id, status: "duplicate" };
    const s = db.stops.find((y) => y.id === x.stop_id);
    const r = TREE.find((y) => y.id === x.reason_id);
    if (!s || !r) return { client_id: x.client_id, status: "rejected", code: "STOP_REASON_REFUSED", message: !s ? "That stop no longer exists." : "That reason is not in the plant's loss tree (it may have been retired)." };
    s.reasons[x.segment ?? 0] = { id: r.id, label: r.label };
    db.used.push(r.id);
    db.seen.push(x.client_id);
    return { client_id: x.client_id, status: "saved" };
  });
  save();
  return res;
}

export function mockSplit(stopId: string, at: string): StopSplitOut {
  const db = load();
  const s = db.stops.find((y) => y.id === stopId);
  if (!s || s.dur == null) throw Object.assign(new Error("A stop that is still running cannot be split yet."), { status: 422, code: "VALIDATION" });
  const start = db.at - s.ago * 60000, end = start + s.dur * 60000, t = Date.parse(at);
  if (t - start < 60000 || end - t < 60000) throw Object.assign(new Error("Each part must be at least one minute long: pick a time inside the stop."), { status: 422, code: "VALIDATION" });
  s.split_at = at;
  save();
  const part = (a: number, b: number, segment: number) => ({ segment, started_at: new Date(a).toISOString(), ended_at: new Date(b).toISOString(), minutes: Math.round((b - a) / 600) / 100 });
  return { stop_id: stopId, split_at: at, parts: [part(start, t, 0), part(t, end, 1)] };
}

export function mockMerge(ids: string[], reasonId: string): StopMergeOut {
  const db = load();
  const r = TREE.find((y) => y.id === reasonId);
  if (!r) throw Object.assign(new Error("That reason is not in the plant's loss tree"), { status: 422, code: "VALIDATION" });
  for (const id of ids) { const s = db.stops.find((y) => y.id === id); if (s) { s.reasons[0] = { id: r.id, label: r.label }; db.used.push(r.id); } }
  save();
  return { merge_group: "sample-group", stop_ids: ids, duplicate: false };
}

export function mockCoverage(lineId: string): StopCoverage {
  const db = load();
  let total = 0, covered = 0;
  for (const s of db.stops) {
    if (s.dur == null) continue;
    const parts = s.split_at ? [[0, (Date.parse(s.split_at) - (db.at - s.ago * 60000)) / 60000], [1, s.dur - (Date.parse(s.split_at) - (db.at - s.ago * 60000)) / 60000]] : [[0, s.dur]];
    for (const [seg, m] of parts) { total += m; if (s.reasons[seg]) covered += m; }
  }
  const pct = total > 0 ? Math.round((1000 * covered) / total) / 10 : null;
  return {
    line_id: lineId, days: 1, by_shift: true, pct, running_minutes: 0, downtime_minutes: Math.round(total * 10) / 10, with_reason_minutes: Math.round(covered * 10) / 10,
    rule: "The share is the minutes of finished stops that have a reason, over the minutes of all finished stops.",
    shifts: [{ key: "sample", label: "Sample shift", start: when(db, 480), end: when(db, 0), downtime_minutes: Math.round(total * 10) / 10, with_reason_minutes: Math.round(covered * 10) / 10, pct }],
  };
}
