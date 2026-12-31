/**
 * The one story of the sample Live page (brief 387). The line alternates every quarter hour between running and a
 * stopped filler; the act-now card, the KPI panel and the machine cards all read it from here, so they cannot disagree.
 * The numbers are the generated fixtures (rules.live_kpi). Sample data.
 */
import { LIVE_KPI_FIXTURES } from "../../features/live/kpi-fixtures";

export function liveSample(nowMs: number) {
  return Math.floor(nowMs / (15 * 60_000)) % 2 === 1 ? LIVE_KPI_FIXTURES.stopped : LIVE_KPI_FIXTURES.healthy;
}

export interface StoryMachine {
  state: "running" | "stopped"; since: number; code: string | null; text: string | null;
  runningShare: number; downMinutes: number; stops: number;
}

/** What the card of the line's `position`-th machine shows now: 0 is the filler, 1 the capper; null past those. */
export function storyMachine(position: number, nowMs: number): StoryMachine | null {
  const sample = liveSample(nowMs);
  const id = ["filler", "capper"][position];
  const m = sample.machines.find((x) => x.id === id);
  if (!m) return null;
  const stopped = m.state === "stopped";
  return {
    state: stopped ? "stopped" : "running",
    since: nowMs - (Date.parse(sample.as_of) - Date.parse(m.since)),
    code: stopped ? "JAM" : null,
    text: stopped ? "Bottle jam at infeed star wheel" : null,
    runningShare: m.oee.availability,
    downMinutes: m.oee.inputs.unplanned_downtime_minutes,
    stops: 1,
  };
}
