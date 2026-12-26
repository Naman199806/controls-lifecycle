/** Sample readings for the offline build only: made-up counters and buffer levels for the line's sample machines. One
 *  machine in seven has no counter, so the page also shows how a missing signal looks. */
import type { Replay } from "../map-overlays/types";
import type { Motion } from "./motion-api";

const MIN = 60_000;
const iso = (ms: number) => new Date(ms).toISOString();
export const sampleRate = (i: number) => 92 + (i % 3) * 4;

export function sampleMotion(lineId: string, machines: ReadonlyArray<{ id: string; name: string }>, replay: Replay | null, now = Date.now()): Motion {
  const start = replay?.shift ? Date.parse(replay.shift.start) : now - 15 * MIN;
  const end = replay?.shift ? Math.min(Date.parse(replay.shift.end), Date.parse(replay.as_of)) : now;
  return {
    line_id: lineId, as_of: iso(now), start: iso(start), end: iso(end), level_fresh_seconds: 600,
    machines: machines.map((m, i) => {
      const counter = i % 7 !== 3;
      // In a replay the counter stands while the sample shift has the machine stopped.
      const stops = (replay?.machines.find((r) => r.id === m.id)?.stops ?? [])
        .map((s) => [Date.parse(s.started_at), s.ended_at ? Date.parse(s.ended_at) : end] as const)
        .filter(([a, b]) => b > start && a < end).sort((a, b) => a[0] - b[0]);
      const steps: { start: string; end: string; per_min: number }[] = [];
      let at = start;
      const step = (to: number, per_min: number) => { if (to > at) { steps.push({ start: iso(at), end: iso(to), per_min }); at = to; } };
      for (const [a, b] of stops) { step(Math.min(a, end), sampleRate(i)); step(Math.min(b, end), 0); }
      step(end, sampleRate(i));
      return {
        id: m.id, name: m.name, counter, last_count_at: counter ? iso(end) : null, silent: null, silent_since: null,
        running: null, old_after_seconds: 150, steps: counter ? steps : [],
        levels: i % 2 ? [] : [{
          name: "Buffer level", unit: "units",
          points: Array.from({ length: Math.floor((end - start) / MIN) + 1 }, (_, j) => ({ ts: iso(start + j * MIN), value: 8 + ((Math.floor(j / 15) + i * 7) % 28) })),
        }],
      };
    }),
  };
}
