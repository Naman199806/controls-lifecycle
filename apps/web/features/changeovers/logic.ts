/** Pure helpers for the changeover screens (brief 216). Detection and statistics are the server's fixed rules; this
 *  file only formats them and keeps the floor's queued taps. Unit-tested. */
import { translator, type Translate } from "../../lib/i18n/index";
import type { Entry, Floor, Op, OpResult, Pair, Run, Template } from "./types";

export interface Queued extends Op { error?: string | null }

export const pairKey = (p: { from_product: string; to_product: string }) => `${p.from_product}→${p.to_product}`;
export function pairLabel(p: { from_product: string; to_product: string }, t: Translate = translator("en")): string {
  if (!p.from_product && !p.to_product) return t("changeover.no_product");
  return `${p.from_product || "?"} → ${p.to_product || "?"}`;
}
export const mins = (v: number | null | undefined, t: Translate = translator("en")) => (v == null ? t("changeover.not_timed") : `${Math.round(v * 10) / 10} min`);

export const STATUS_TEXT: Record<string, string> = {
  done: "Done", in_progress: "In progress", never_reached_rate: "Never reached rate", no_count_data: "No count data",
};

/** "+4 min over plan", "on plan", or "" when either number is missing. */
export function againstPlan(e: Pick<Entry, "minutes" | "planned_minutes">): string {
  if (e.minutes == null || e.planned_minutes == null) return "";
  const d = Math.round((e.minutes - e.planned_minutes) * 10) / 10;
  return d > 0 ? `${d} min over plan` : d < 0 ? `${-d} min under plan` : "on plan";
}

/** One pair's changeovers, oldest first, timed ones only: the trend. */
export function trend(log: Entry[], pair: Pick<Pair, "from_product" | "to_product">): Entry[] {
  return log.filter((e) => pairKey(e) === pairKey(pair) && e.minutes != null).sort((a, b) => Date.parse(a.start) - Date.parse(b.start));
}

/** What a new SMED project is filled with (brief 201 fields). The person can change all of it before creating. */
export function projectPrefill(p: Pair): { title: string; description: string } {
  const slow = p.most_variable.map((id) => p.steps.find((s) => s.id === id)?.name).filter(Boolean);
  return {
    title: `SMED: shorten changeover ${pairLabel(p)}`.slice(0, 200),
    description: [
      `Changeover ${pairLabel(p)}: median ${mins(p.median_minutes)}, best ${mins(p.best_minutes)} over ${p.timed} timed changeovers${p.planned_minutes ? `, planned ${mins(p.planned_minutes)}` : ""}.`,
      slow.length ? `Steps that vary most: ${slow.join(", ")}.` : "",
    ].filter(Boolean).join(" "),
  };
}

/** One "name | internal or external | target minutes" line per step. Returns an error sentence instead of guessing. */
export function parseSteps(text: string): { steps: Template["steps"]; error: string } {
  const steps: Template["steps"] = [];
  const lines = text.split("\n").map((l) => l.trim()).filter(Boolean);
  for (const [n, line] of lines.entries()) {
    const [name, kind = "internal", target = ""] = line.split("|").map((x) => x.trim());
    const t = target === "" ? null : Number(target);
    if (!name || (kind.toLowerCase() !== "internal" && kind.toLowerCase() !== "external") || (t !== null && !(t > 0))) {
      return { steps: [], error: `Line ${n + 1}: write "name | internal or external | target minutes".` };
    }
    const id = name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 70) || "step";
    steps.push({ id: steps.some((s) => s.id === id) ? `${id}-${n}` : id, name: name.slice(0, 200), kind: kind.toLowerCase() as "internal" | "external", target_minutes: t });
  }
  return { steps, error: "" };
}
export const stepsText = (steps: Template["steps"]) => steps.map((s) => [s.name, s.kind, s.target_minutes ?? ""].join(" | ").replace(/ \| $/, "")).join("\n");

export function parseQueue(raw: string | null | undefined): Queued[] {
  try {
    const v = JSON.parse(raw ?? "[]");
    return Array.isArray(v) ? v.filter((x): x is Queued => !!x && typeof x.client_id === "string" && typeof x.op === "string" && typeof x.run_id === "string" && typeof x.at === "string") : [];
  } catch { return []; }
}
export const waiting = (q: Queued[]) => q.filter((x) => !x.error);

/** Saved and already-saved entries leave the queue; a rejected one stays, with the reason, until it is discarded. */
export function applyResults(q: Queued[], results: OpResult[]): Queued[] {
  const by = new Map(results.map((r) => [r.client_id, r]));
  return q.flatMap((x) => {
    const r = by.get(x.client_id);
    if (!r) return [x];
    return r.status === "rejected" ? [{ ...x, error: r.message ?? "The server did not accept this." }] : [];
  });
}

/** The changeovers running now as this phone should show them: what the server said, plus what still waits here. */
export function applyOps(floor: Floor, ops: Queued[]): Run[] {
  const runs = new Map(floor.open_runs.map((r) => [r.run_id, { ...r, done: { ...r.done } }]));
  for (const o of ops.filter((x) => x.line_id === floor.line_id && !x.error).sort((a, b) => a.at.localeCompare(b.at))) {
    if (o.op === "start" && !runs.has(o.run_id)) {
      const t = templateFor(floor.templates, o.from_product ?? "", o.to_product ?? "");
      runs.set(o.run_id, { run_id: o.run_id, from_product: o.from_product ?? "", to_product: o.to_product ?? "", started_at: o.at,
        planned_minutes: t?.planned_minutes ?? null, steps: t?.steps ?? [], done: {} });
    }
    const run = runs.get(o.run_id);
    if (!run) continue;
    if (o.op === "step" && o.step_id) run.done[o.step_id] = o.at;
    if (o.op === "undo" && o.step_id) delete run.done[o.step_id];
    if (o.op === "finish") runs.delete(o.run_id);
  }
  return [...runs.values()].sort((a, b) => b.started_at.localeCompare(a.started_at));
}

/** The pair's own template, else the line's default (empty pair). */
export function templateFor(templates: Template[], from: string, to: string): Template | undefined {
  return templates.find((t) => t.from_product === from && t.to_product === to) ?? templates.find((t) => !t.from_product && !t.to_product);
}

/** Minutes each ticked step took: from the tick before it (the first: from the start). Same rule as the server. */
export function tickedMinutes(run: Run): Record<string, number> {
  const out: Record<string, number> = {};
  let prev = Date.parse(run.started_at);
  for (const [id, at] of Object.entries(run.done).sort((a, b) => Date.parse(a[1]) - Date.parse(b[1]))) {
    const t = Date.parse(at);
    if (t < Date.parse(run.started_at)) continue;
    out[id] = Math.round((t - prev) / 6000) / 10;
    prev = t;
  }
  return out;
}

/** Demo only: the sample log plus what was done in this browser (crew and notes, and changeovers run on the floor). */
export function withDemoOps(log: Entry[], ops: Queued[], lineId: string): Entry[] {
  const mine = ops.filter((o) => o.line_id === lineId);
  const out = log.map((e) => {
    const d = mine.filter((o) => o.op === "details" && o.run_id === e.run_id).at(-1);
    return d ? { ...e, crew: d.crew ?? e.crew, notes: d.notes ?? e.notes } : e;
  });
  for (const end of mine.filter((o) => o.op === "finish" && !log.some((e) => e.run_id === o.run_id))) {
    const start = mine.find((o) => o.op === "start" && o.run_id === end.run_id);
    if (!start) continue;
    out.push({ key: start.run_id, run_id: start.run_id, from_product: start.from_product ?? "", to_product: start.to_product ?? "", start: start.at,
      end: end.at, minutes: Math.round((Date.parse(end.at) - Date.parse(start.at)) / 6000) / 10, planned_minutes: null, status: "done",
      source: "floor", shift: "", crew: "", notes: "", steps: [], rule: "", values: [], raw_removed: false });
  }
  return out.sort((a, b) => Date.parse(b.start) - Date.parse(a.start));
}
