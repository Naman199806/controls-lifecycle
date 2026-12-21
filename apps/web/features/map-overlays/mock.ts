/** Sample history for the offline build (no API configured): invented shifts, stops, buffer levels, PM tasks and tag
 *  health for the line's sample machines. The page labels it as sample data. */
import type { PmTaskLike, Replay, ReplayShift, ReplayStop, SignalLike } from "./types";

const HOUR = 3_600_000;
const NAMES = ["A", "B", "C"];
type Machines = ReadonlyArray<{ id: string; name: string }>;

const iso = (ms: number) => new Date(ms).toISOString();

/** The last `count` whole 8-hour shifts (06, 14 and 22 h UTC), newest first. */
export function sampleShifts(now: number, count = 6): ReplayShift[] {
  const last = Math.floor((now - 6 * HOUR) / (8 * HOUR)) * 8 * HOUR + 6 * HOUR - 8 * HOUR;
  return Array.from({ length: count }, (_, i) => {
    const start = last - i * 8 * HOUR;
    return { name: NAMES[Math.floor((new Date(start).getUTCHours() - 6 + 24) % 24 / 8)], day: iso(start - 6 * HOUR).slice(0, 10), start: iso(start), end: iso(start + 8 * HOUR) };
  });
}

export function sampleReplay(lineId: string, machines: Machines, startIso: string | null, now = Date.now()): Replay {
  const shifts = sampleShifts(now);
  const shift = shifts.find((s) => s.start === startIso) ?? shifts[0];
  const t0 = Date.parse(shift.start);
  const k = shifts.indexOf(shift);
  const stop = (from: number, mins: number, state: ReplayStop["state"], reason: string, planned = false): ReplayStop =>
    ({ state, started_at: iso(t0 + from * 60_000), ended_at: iso(t0 + (from + mins) * 60_000), reason_code: null, reason_text: reason, planned });
  return {
    line_id: lineId, tz: "UTC", as_of: iso(now), shifts, shift, unassigned_stops: 0, basis: "Sample data.",
    machines: machines.map((m, i) => ({
      id: m.id, name: m.name,
      seen: [[shift.start, shift.end]],
      // The second machine stops most and its neighbours wait for it, so the constraint can be told.
      stops: i === 1
        ? [stop(40 + k, 25, "faulted", "Cap chute empty"), stop(200, 35, "faulted", "Cap chute empty"), stop(400, 12, "stopped", "Guard door open")]
        : [stop(45 + k, 30, "stopped", i < 1 ? "Blocked downstream" : "Starved upstream"),
           stop(205, 40, "stopped", i < 1 ? "Blocked downstream" : "Starved upstream"),
           ...(i === 0 ? [stop(300, 8, "faulted", "Bottle jam"), stop(420, 30, "stopped", "Clean in place", true)] : [])],
      buffers: i % 2 ? [] : [{ name: "Buffer level", unit: "units", points: Array.from({ length: 480 }, (_, j) => ({ ts: iso(t0 + j * 60_000), value: 8 + ((Math.floor(j / 15) + i * 7) % 28) })) }],
    })),
  };
}

export function sampleTasks(machines: Machines, now = Date.now()): PmTaskLike[] {
  const ago = (days: number) => iso(now - days * 24 * HOUR);
  const plan: Array<[string, number, number | null]> = [["Inspect filling valves", 7, 12], ["Replace capping chucks", 90, 87], ["Clean glue roller", 30, 4], ["Replace servo batteries", 365, null]];
  return machines.flatMap((m, i) => {
    const [title, every, done] = plan[i % plan.length];
    return [{ machine_id: m.id, title, status: "active", interval_days: every, last_done_at: done == null ? null : ago(done) }];
  });
}

export function sampleSignals(machines: Machines, now = Date.now()): SignalLike[] {
  return machines.flatMap((m, i) => Array.from({ length: 3 }, (_, j) => ({
    machine_id: m.id, findings: i === 2 && j < 2 ? [{ code: "frozen", ongoing: true, since: iso(now - 26 * 60_000) }] : [],
  })));
}
