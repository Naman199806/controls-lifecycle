/** Offline sample (no API configured): a run kept in memory. It is always a simulator, and its figures are made up. */
import { SAMPLE_IDENTITY } from "@/features/connections/identity-api";
import type { Report, Run, StartBody, TapBody } from "./api";
import { standing } from "./logic";

const runs = new Map<string, Report>();
const limits = (minutes: number, cycle = 0): Report["run"]["limits"] => ({
  minutes, stop_s: Math.max(10, cycle), counter_read_s: 10, clock_s: 10, late_p95_s: 60, read_share: 0.98,
  min_minutes: 30, pull_minutes: 4,
});

function judged(r: Report): Report {
  const taps = standing(r.taps);
  const at = (kind: string) => taps.filter((t) => t.kind === kind);
  const stops = at("stopped").map((t) => {
    const end = at("running").find((x) => x.at > t.at)?.at ?? null;
    return { theirs_start: t.at, theirs_end: end, ours_start: t.at, ours_end: end, ok: true };
  });
  const n = stops.length;
  const first = at("counter_start")[0]?.value;
  const last = at("counter_end").at(-1)?.value;
  const parts = first != null && last != null ? last - first : null;
  const line = (key: Report["lines"][number]["key"], verdict: Report["overall"], theirs: number | null,
    ours: number | null, reason: string | null = null) => ({ key, verdict, theirs, ours, reason, cause: null });
  const stop = (key: "stops_seen" | "stops_unseen") => n ? line(key, "pass", n, n) : line(key, "cannot_say", 0, 0, "no_stop");
  const lines = [
    stop("stops_seen"), stop("stops_unseen"),
    parts == null ? line("parts", "cannot_say", null, null, "no_counter_entries") : line("parts", "pass", parts, parts),
    at("cable_in").length ? line("outage", "pass", 5, 0) : line("outage", "not_tried", null, null),
    line("clock", "pass", 0, 0.4), line("lateness", "pass", 1.1, 2.3), line("read_share", "pass", 98, 99.6),
  ];
  const verdicts = lines.map((x) => x.verdict);
  return { ...r, stops, lines,
    overall: verdicts.includes("fail") ? "fail" : verdicts.includes("cannot_say") ? "cannot_say" : "pass" };
}

const get = (id: string): Report => {
  const r = runs.get(id);
  if (!r) throw new Error("test not found");
  return structuredClone(judged(r));
};

export const sample = {
  list: (connectionId: string): Run[] =>
    [...runs.values()].filter((r) => r.run.connection_id === connectionId).map((r) => structuredClone(r.run)).reverse(),
  start(connectionId: string, body: StartBody, machineName: string): Report {
    const now = new Date();
    const id = `sample-test-${runs.size + 1}`;
    runs.set(id, {
      run: { id, connection_id: connectionId, machine_id: body.machine_id, machine_name: machineName,
        person_name: body.person_name, started_at: now.toISOString(),
        ends_at: new Date(now.getTime() + body.minutes * 60_000).toISOString(), stopped_at: null, running: true,
        source: "simulator", limits: limits(body.minutes, body.plc_cycle_s) },
      as_of: now.toISOString(), kept_at: null, endpoint_label: "Sample PLC", line_name: "Filler line 1", clock_corrected: false,
      identity: SAMPLE_IDENTITY, simulator: null,
      taps: [], overall: "cannot_say", lines: [], stops: [],
    });
    return get(id);
  },
  get,
  tap(id: string, body: TapBody): Report {
    runs.get(id)?.taps.push({ kind: body.kind, value: body.value ?? null, at: new Date().toISOString() });
    return get(id);
  },
  stop(id: string): Report {
    const r = runs.get(id);
    if (r) r.run = { ...r.run, running: false, stopped_at: new Date().toISOString() };
    return get(id);
  },
};
