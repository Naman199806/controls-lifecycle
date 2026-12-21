/** Pure overlay rules (brief 313): each turns stored facts into a worded mark per machine. No I/O, no AI, nothing is
 *  decided about parts. The 2D map and the 3D view draw the same marks. */
import { CONSTRAINT_RULE, CONSTRAINT_SOURCE } from "../line-map/state";
import type { ConstraintStep } from "./replay";
import type { Level, Mark, Marks, OverlayId, PmTaskLike, Replay, ReplayStop, SignalLike } from "./types";

export const PM_SOON_DAYS = 7;
const DAY_MS = 86_400_000;

export const OVERLAYS: ReadonlyArray<{ id: OverlayId; label: string; rule: string; source: string }> = [
  {
    id: "heat", label: "Minutes lost",
    rule: "Minutes of unplanned stops per machine in the shift up to the moment shown; overlaps count once and planned time is taken out. A stop logged as starved or blocked counts too. The strongest colour is the most minutes on this line.",
    source: "Stored stop log; the shift report's unplanned-minutes rule",
  },
  {
    id: "pm", label: "PM due",
    rule: `A task is due on its last-done date plus its interval in days; "due soon" is within ${PM_SOON_DAYS} days. As of today, also while replaying. Tasks counted by hours are not judged here.`,
    source: "The line's PM task list",
  },
  {
    id: "health", label: "Data health",
    rule: "A tag is quiet when it has sent nothing for 5 times its usual interval (at least 60 s), and stuck when a count does not change while the machine runs. Last 24 hours, as of now, also while replaying.",
    source: "Data health rules (Data quality page)",
  },
  {
    id: "constraint", label: "Constraint",
    rule: `${CONSTRAINT_RULE} Shown as the share of the shift so far. History holds stops only: without stored starved or blocked stops the machines tie and none is named.`,
    source: CONSTRAINT_SOURCE,
  },
];

type Span = [number, number];

function merge(spans: Span[]): Span[] {
  const out: Span[] = [];
  for (const [a, b] of [...spans].sort((x, y) => x[0] - y[0])) {
    const last = out[out.length - 1];
    if (last && a <= last[1]) last[1] = Math.max(last[1], b);
    else out.push([a, b]);
  }
  return out;
}

const total = (spans: ReadonlyArray<Span>) => spans.reduce((sum, [a, b]) => sum + b - a, 0);

/** Unplanned stop time in [start, until), in ms: the union of unplanned stops less any planned time. */
export function lostMs(stops: ReadonlyArray<ReplayStop>, start: number, until: number): number {
  const clip = (planned: boolean) => merge(stops.filter((s) => s.planned === planned).flatMap((s): Span[] => {
    const a = Math.max(start, Date.parse(s.started_at)), b = Math.min(until, s.ended_at ? Date.parse(s.ended_at) : until);
    return b > a ? [[a, b]] : [];
  }));
  const planned = clip(true), unplanned = clip(false);
  const overlap = unplanned.reduce((sum, [a, b]) => sum + planned.reduce((n, [c, d]) => n + Math.max(0, Math.min(b, d) - Math.max(a, c)), 0), 0);
  return total(unplanned) - overlap;
}

const mark = (overlay: OverlayId, level: Level, text: string): Mark => ({ overlay, level, text });

export function heatMarks(replay: Replay, until: number): Map<string, Mark> {
  if (!replay.shift) return new Map();
  const start = Date.parse(replay.shift.start);
  const lost = replay.machines.map((m) => ({
    m, ms: lostMs(m.stops, start, until),
    known: m.stops.length > 0 || m.seen.some(([a]) => Date.parse(a) < until),
  }));
  const worst = Math.max(0, ...lost.map((x) => x.ms));
  return new Map(lost.map(({ m, ms, known }) => {
    const level: Level = ms <= 0 ? 0 : ms >= (worst * 2) / 3 ? 3 : ms >= worst / 3 ? 2 : 1;
    return [m.id, mark("heat", level, known ? `${Math.round(ms / 60_000)} min lost` : "Lost time: no record")];
  }));
}

export function pmMarks(tasks: ReadonlyArray<PmTaskLike>, machineIds: ReadonlyArray<string>, now: number): Map<string, Mark> {
  return new Map(machineIds.map((id) => {
    const mine = tasks.filter((t) => t.machine_id === id && t.status === "active" && t.interval_days);
    const dated = mine.filter((t) => t.last_done_at)
      .map((t) => ({ title: t.title, due: Date.parse(t.last_done_at!) + t.interval_days! * DAY_MS }))
      .sort((a, b) => a.due - b.due);
    const overdue = dated.filter((t) => t.due < now);
    let m: Mark;
    if (overdue.length) m = mark("pm", 3, `PM overdue: ${overdue[0].title}${overdue.length > 1 ? ` +${overdue.length - 1}` : ""}`);
    else if (dated.length && dated[0].due - now <= PM_SOON_DAYS * DAY_MS)
      m = mark("pm", 2, `PM due in ${Math.ceil((dated[0].due - now) / DAY_MS)} d: ${dated[0].title}`);
    else if (dated.length < mine.length) m = mark("pm", 1, "PM: no last-done date");
    else m = mark("pm", 0, mine.length ? "PM not due" : "No PM by date");
    return [id, m];
  }));
}

/** `signals` is null while the line has no live connection to check. */
export function healthMarks(signals: ReadonlyArray<SignalLike> | null, machineIds: ReadonlyArray<string>, time: (iso: string) => string): Map<string, Mark> {
  return new Map(machineIds.map((id) => {
    const mine = signals?.filter((s) => s.machine_id === id) ?? [];
    const quiet = mine.flatMap((s) => s.findings.filter((f) => f.code === "frozen" && f.ongoing).slice(0, 1));
    let m: Mark;
    if (!mine.length) m = mark("health", 1, signals ? "No tags mapped" : "No live connection");
    else if (quiet.length) {
      const since = quiet.map((f) => f.since).sort()[0];
      m = mark("health", quiet.length === mine.length ? 3 : 2, `${quiet.length} of ${mine.length} tags quiet since ${time(since)}`);
    } else m = mark("health", 0, `${mine.length} tags reporting`);
    return [id, m];
  }));
}

export function constraintMarks(timeline: ReadonlyArray<ConstraintStep>, machineIds: ReadonlyArray<string>, until: number): Map<string, Mark> {
  const steps = timeline.filter((s) => s.at < until);
  const named = steps.filter((s) => s.id).length;
  return new Map(machineIds.map((id) => {
    const share = steps.length ? Math.round((steps.filter((s) => s.id === id).length / steps.length) * 100) : 0;
    const top = named && share > 0 && machineIds.every((o) => steps.filter((s) => s.id === o).length <= steps.filter((s) => s.id === id).length);
    return [id, mark("constraint", top ? 3 : share ? 1 : 0, named ? `Constraint ${share}% of shift` : "Constraint: cannot tell")];
  }));
}

export function combine(maps: ReadonlyArray<Map<string, Mark>>): Marks {
  const out = new Map<string, Mark[]>();
  for (const m of maps) for (const [id, v] of m) out.set(id, [...(out.get(id) ?? []), v]);
  return out;
}
