/** Sample data only (offline build, ?sample=N): what the made-up machines of a long line are doing, so that the line has
 *  two stops, a queue waiting behind one, machines with no data and one holding the line back. Read-only. */
import type { LineLive, LiveMachine } from "../live/types";

const FIXES: Record<string, string> = {
  "Label reel empty": "Fit the spare reel, then jog three labels to check they line up.",
  "Film broke": "Thread the film again, then check the roller tension before restarting.",
};

export const sampleFix = (reason: string | null): string | null => FIXES[reason ?? ""] ?? null;

export function sampleStates(live: LineLive, nowMs = Date.now()): LineLive {
  const n = live.machines.length;
  if (!n || !live.machines.every((m) => m.id.startsWith("sample-"))) return live;
  const at = (share: number) => Math.max(0, Math.min(n - 1, Math.round(n * share) - 1));
  const minute = Math.floor(nowMs / 60_000) * 60_000;
  const ago = (minutes: number) => new Date(minute - minutes * 60_000).toISOString();
  const long = n > 12;
  const first = at(0.55), second = long ? at(0.93) : -1;
  const waiting = new Set(long ? [1, 2, 3, 4, 5].map((k) => first + k) : []);
  const silent = new Set(long ? [at(0.2), ...(n >= 60 ? [at(0.35), at(0.8)] : [])] : []);
  const holding = long ? at(0.25) : 0;
  const machines = live.machines.map((m, i): LiveMachine => {
    const base = { ...m, source: m.source ?? "mqtt" as const, stale: false, reason_code: null, reason_text: null, last_seen: live.as_of };
    if (i === first || i === second) {
      const reason = i === first ? "Label reel empty" : "Film broke";
      return { ...base, state: "stopped", state_label: "Stopped", reason_text: reason, since: ago(i === first ? 6 : 14) };
    }
    if (waiting.has(i)) return { ...base, state: "idle", state_label: "Idle", reason_code: "STARVED", reason_text: "Waiting for product", since: ago(5) };
    if (silent.has(i)) return { ...base, state: "unknown", state_label: "No live data", stale: true, since: null, source: null, last_seen: null };
    return { ...base, state: "running", state_label: "Running", since: ago(i === holding ? 300 : 40) };
  });
  return { ...live, machines };
}
