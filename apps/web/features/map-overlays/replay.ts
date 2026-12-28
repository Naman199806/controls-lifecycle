/** Pure: what each machine was doing at one moment of a stored shift, and which one held the line back. No I/O.
 *  The frames are the live line's own shape, so the map draws a past moment the same way it draws now. */
import { constraintOf, orderInDoubt, trackActive } from "../line-map/state";
import type { LiveMachine } from "../live/types";
import type { Replay, ReplayMachine, ReplayStop } from "./types";

export const SPEEDS = [1, 5, 10, 30, 60] as const;
export const STEP_MS = 60_000;
const BUFFER_FRESH_MS = 10 * 60_000;

/** A stored stop whose reason says the machine waited for a neighbour is waiting, not its own stop (as on the live map). */
export function waitingKind(s: Pick<ReplayStop, "reason_code" | "reason_text">): "starved" | "blocked" | null {
  const why = `${s.reason_code ?? ""} ${s.reason_text ?? ""}`.toLowerCase();
  const starved = why.includes("starv"), blocked = why.includes("block");
  return starved === blocked ? null : starved ? "starved" : "blocked";
}

/** The end of a replay: the shift's end, or now while it is still running. */
export function replayEnd(replay: Replay): number {
  return replay.shift ? Math.min(Date.parse(replay.shift.end), Date.parse(replay.as_of)) : 0;
}

function machineAt(m: ReplayMachine, t: number, shiftStart: number): LiveMachine {
  let stop: ReplayStop | undefined, lastEnd = shiftStart;
  for (const s of m.stops) {
    const a = Date.parse(s.started_at), b = s.ended_at ? Date.parse(s.ended_at) : Infinity;
    if (a <= t && t < b) { if (!stop || a >= Date.parse(stop.started_at)) stop = s; }
    else if (b <= t) lastEnd = Math.max(lastEnd, b);
  }
  const span = m.seen.find(([a, b]) => Date.parse(a) <= t && t <= Date.parse(b));
  const waiting = stop ? waitingKind(stop) : null;
  const state: LiveMachine["state"] = stop ? (waiting ? "idle" : stop.state) : span ? "running" : "unknown";
  const since = stop ? stop.started_at : span ? new Date(Math.max(lastEnd, Date.parse(span[0]))).toISOString() : null;
  const at = new Date(t).toISOString();
  return {
    id: m.id, name: m.name, href: `/machines/${m.id}`, state, state_label: state, since,
    duration_seconds: since ? Math.max(0, Math.round((t - Date.parse(since)) / 1000)) : null,
    reason_code: stop?.reason_code ?? null, reason_text: stop?.reason_text ?? (waiting ? waiting : null),
    source: null, last_seen: at, stale: false, running_pct_today: null, downtime_minutes_today: null, stops_today: 0,
    parameters: m.buffers.flatMap((b, i) => {
      let value: { ts: string; value: number } | undefined;
      for (const p of b.points) { if (Date.parse(p.ts) > t) break; value = p; }
      return value && t - Date.parse(value.ts) <= BUFFER_FRESH_MS
        ? [{ id: `${m.id}-buffer-${i}`, name: b.name, unit: b.unit, status: "in_control", lsl: null, usl: null, last_value: value.value, last_ts: value.ts, values: [] }]
        : [];
    }),
  };
}

export function frameAt(replay: Replay, t: number): LiveMachine[] {
  const start = replay.shift ? Date.parse(replay.shift.start) : t;
  return replay.machines.map((m) => machineAt(m, t, start));
}

export interface ConstraintStep { at: number; id: string | null }

/** The machine holding the line back at each minute of the replay, by the same active-period rule as the live map. */
export function constraintTimeline(replay: Replay, off: ReadonlyMap<string, number> = new Map()): ConstraintStep[] {
  if (!replay.shift) return [];
  const out: ConstraintStep[] = [];
  let active = new Map<string, number>();
  for (let at = Date.parse(replay.shift.start); at < replayEnd(replay); at += STEP_MS) {
    const frame = frameAt(replay, at);
    active = trackActive(active, frame);
    out.push({ at, id: orderInDoubt(active, off) ? null : constraintOf(active, frame) });
  }
  return out;
}

export function constraintAt(timeline: ReadonlyArray<ConstraintStep>, t: number): string | null {
  let id: string | null = null;
  for (const step of timeline) { if (step.at > t) break; id = step.id; }
  return id;
}
