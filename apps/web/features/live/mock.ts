/** Simulated line for mock mode (no API configured). Deterministic function of the minute of the
 *  viewer's day, so each poll moves the line forward: a filler that jams every 45 min, a capper that
 *  faults every 2 h, a labeler that is starved once an hour, and a case packer with no collector yet.
 *  The first two machines (filler, capper) follow lib/mock/live-story, the same story the live KPI panel tells.
 *  Synthetic names and values only. */
import { storyMachine } from "../../lib/mock/live-story";
import type { LineLive, LiveMachine, LiveParameter, LiveState } from "./types";

const MIN = 60_000;

interface Sim {
  id: string;
  name: string;
  source: "opcua" | "mqtt" | null;
  cycle: number;  // minutes
  /** state at minute m of the machine's cycle */
  stateAt: (m: number) => { state: LiveState; code?: string; text?: string };
  params: Array<{ name: string; unit: string; base: number; amp: number; lsl?: number; usl?: number }>;
}

const SIMS: Sim[] = [
  {
    id: "sim-filler", name: "Filler", source: "mqtt", cycle: 45,
    stateAt: (m) => (m >= 25 && m < 30 ? { state: "stopped", code: "JAM", text: "Bottle jam at infeed star wheel" } : { state: "running" }),
    params: [
      { name: "Product temperature", unit: "°C", base: 4.2, amp: 0.4, lsl: 2, usl: 6 },
      { name: "Fill level", unit: "mm", base: 62, amp: 1.2 },
    ],
  },
  {
    id: "sim-capper", name: "Capper", source: "mqtt", cycle: 120,
    stateAt: (m) => (m >= 5 && m < 14 ? { state: "faulted", code: "E104", text: "Servo drive overload" } : { state: "running" }),
    params: [{ name: "Cap torque", unit: "N·m", base: 2.4, amp: 0.25, lsl: 1.8, usl: 3.0 }],
  },
  {
    id: "sim-labeler", name: "Labeler", source: "opcua", cycle: 60,
    stateAt: (m) => (m >= 8 && m < 15 ? { state: "idle", code: "STARVED", text: "Waiting for bottles" } : { state: "running" }),
    params: [{ name: "Cycle time", unit: "s", base: 14.8, amp: 0.6 }, { name: "Line speed", unit: "bpm", base: 240, amp: 8 }],
  },
  { id: "sim-packer", name: "Case packer", source: null, cycle: 60, stateAt: () => ({ state: "unknown" }), params: [] },
];

const LABEL: Record<LiveState, string> = { running: "Running", stopped: "Stopped", faulted: "Faulted", idle: "Idle", unknown: "No live data" };

function wave(t: number, seed: number): number {
  return Math.sin(t / 97_000 + seed) * 0.6 + Math.sin(t / 23_000 + seed * 2) * 0.3 + Math.sin(t / 7_000 + seed * 3) * 0.1;
}


/** `onLine`: the line's real (mock) machines; each takes the behaviour of the simulator at its position,
 *  and the fourth and later have no collector. Without it the four simulated machines are used. */
export function simulateLine(lineId: string, lineName: string, nowMs = Date.now(), dayStartIso?: string,
  onLine?: Array<{ id: string; name: string }>): LineLive {
  const dayStart = dayStartIso ? Date.parse(dayStartIso) : new Date(new Date(nowMs).setHours(0, 0, 0, 0)).getTime();
  const sims: Sim[] = onLine
    ? onLine.map((m, i) => ({ ...SIMS[Math.min(i, SIMS.length - 1)], id: m.id, name: m.name }))
    : SIMS;
  const machines: LiveMachine[] = sims.map((sim, i) => {
    const minuteOf = (t: number) => {
      const m = Math.floor((t - dayStart) / MIN);
      return ((m % sim.cycle) + sim.cycle) % sim.cycle;
    };
    const story = storyMachine(i, nowMs);
    const cur: { state: LiveState; code?: string; text?: string } = story
      ? { state: story.state, code: story.code ?? undefined, text: story.text ?? undefined }
      : sim.stateAt(minuteOf(nowMs));
    // walk back minute by minute to find when the current state began (bounded: one cycle)
    let since = nowMs - (nowMs % MIN);
    for (let k = 1; !story && k <= sim.cycle; k++) {
      const t = since - MIN;
      if (sim.stateAt(minuteOf(t)).state !== cur.state || t < dayStart) break;
      since = t;
    }
    // downtime today: stopped / faulted minutes from day start (capped walk of 24 h)
    let down = 0, stops = 0, prevDown = false;
    for (let t = Math.max(dayStart, nowMs - 24 * 60 * MIN); t < nowMs; t += MIN) {
      const st = sim.stateAt(minuteOf(t)).state;
      const isDown = st === "stopped" || st === "faulted";
      if (isDown) down += Math.min(MIN, nowMs - t) / MIN;
      if (isDown && !prevDown) stops++;
      prevDown = isDown;
    }
    const windowMin = Math.max((nowMs - dayStart) / MIN, 1);
    if (story) { since = story.since; down = story.downMinutes; stops = story.stops; }
    const params: LiveParameter[] = sim.params.map((p, j) => {
      const values = Array.from({ length: 30 }, (_, k) => {
        const t = nowMs - (29 - k) * 10_000;
        return { ts: new Date(t).toISOString(), value: +(p.base + p.amp * wave(t, i * 7 + j)).toFixed(3) };
      });
      const last = values[values.length - 1];
      return { id: `${sim.id}-p${j}`, name: p.name, unit: p.unit, status: "in_control", lsl: p.lsl ?? null, usl: p.usl ?? null,
        last_value: last.value, last_ts: last.ts, values };
    });
    const known = cur.state !== "unknown";
    return {
      id: sim.id, name: sim.name, href: `/machines/${sim.id}`, state: cur.state, state_label: LABEL[cur.state],
      since: known ? new Date(since).toISOString() : null, duration_seconds: known ? Math.round((nowMs - since) / 1000) : null,
      reason_code: cur.state === "running" ? null : cur.code ?? null, reason_text: cur.state === "running" ? null : cur.text ?? null,
      source: sim.source, last_seen: known ? new Date(nowMs - 4_000).toISOString() : null, stale: !known,
      running_pct_today: story ? story.runningShare : known ? Math.max(0, (windowMin - down) / windowMin) : null,
      downtime_minutes_today: known ? Math.round(down * 10) / 10 : null, stops_today: known ? stops : 0, parameters: params,
    };
  });
  const counts = { running: 0, stopped: 0, faulted: 0, idle: 0, unknown: 0 };
  for (const m of machines) counts[m.state]++;
  return {
    line: { id: lineId, name: lineName }, as_of: new Date(nowMs).toISOString(), day_start: new Date(dayStart).toISOString(),
    refresh_seconds: 10, live_connected: true, counts,
    running_basis: "Share of the window (day start to now) not inside a stopped or faulted event. Idle time counts as available, not as running down.",
    machines,
  };
}
