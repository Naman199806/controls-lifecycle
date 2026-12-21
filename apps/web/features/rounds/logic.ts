/**
 * Operator round rules for the browser (brief 218): the same limits and period statuses as store.rounds_rules, so the
 * phone can say "add a note" with no signal. The server judges every answer again. Pure: unit-tested.
 */
import { translator, type Translate } from "../../lib/i18n/index";
import type { Answer, Checkpoint, Period, QueuedRun, Round, RunResult, Status } from "./types";

const EN = translator("en");

export const QUEUE_KEY = "racklore.rounds.outbox.v1";

export const num = (v: unknown): number | null => {
  if (typeof v === "number") return Number.isFinite(v) ? v : null;
  const s = String(v ?? "").trim().replace(",", ".");
  const n = Number(s);
  return s && Number.isFinite(n) ? n : null;
};

export function answered(cp: Checkpoint, a: Answer | undefined): boolean {
  if (!a) return false;
  if (cp.type === "reading") return num(a.value) !== null;
  if (cp.type === "choice") return !!a.choice;
  return !!a.result;
}

export function isAbnormal(cp: Checkpoint, a: Answer): boolean {
  if (cp.type === "reading") {
    const v = num(a.value);
    return v !== null && ((cp.min != null && v < cp.min) || (cp.max != null && v > cp.max));
  }
  if (cp.type === "choice") return !!a.choice && !(cp.normal ?? []).includes(a.choice);
  return a.result === "not_ok";
}

/** What stops this answer being sent, in words; null when it is complete. */
export function problem(cp: Checkpoint, a: Answer | undefined, hasPhoto: boolean, t: Translate = EN): string | null {
  if (!a || !answered(cp, a)) return t("run.not_answered");
  const photo = hasPhoto || !!a.photo_ref;
  if (cp.type === "photo" && !photo) return t("run.take_the_photo");
  if (isAbnormal(cp, a) && !photo && !a.note?.trim()) return t("run.need_note");
  return null;
}

export function limitsLabel(cp: Checkpoint, t: Translate = EN): string {
  const u = cp.unit ? ` ${cp.unit}` : "";
  if (cp.min != null && cp.max != null) return `${t("run.between", { min: cp.min, max: cp.max })}${u}`;
  if (cp.min != null) return `${t("run.at_least", { min: cp.min })}${u}`;
  if (cp.max != null) return `${t("run.at_most", { max: cp.max })}${u}`;
  return cp.unit ?? "";
}

export function periodStatus(p: Period, now: Date): Status {
  if (p.finished_at) return Date.parse(p.finished_at) <= Date.parse(p.end) ? "done" : "late";
  if (now.getTime() < Date.parse(p.end)) return "due";
  return now.getTime() < Date.parse(p.late_until) ? "overdue" : "skipped";
}

/** The period a round done now counts for: the oldest unfinished one still open, else the one just finished. */
export function periodNow(round: Round, now: Date): { period: Period; status: Status } | null {
  const t = now.getTime();
  const started = round.periods.filter((p) => Date.parse(p.start) <= t && t < Date.parse(p.late_until));
  const hit = started.find((p) => !p.finished_at) ?? started.at(-1);
  return hit ? { period: hit, status: periodStatus(hit, now) } : null;
}

export type DueStatus = Status | "unscheduled";
export interface DueItem { round: Round; status: DueStatus; period: Period | null }
const ORDER: Record<DueStatus, number> = { overdue: 0, due: 1, unscheduled: 2, late: 3, done: 3, skipped: 3 };

export function dueList(rounds: Round[], now: Date, queue: QueuedRun[]): DueItem[] {
  return rounds.map((round): DueItem => {
    const sent = new Set(queue.filter((q) => q.run.section_id === round.section_id && q.run.period_start).map((q) => Date.parse(q.run.period_start as string)));
    const periods = round.periods.map((p) => (!p.finished_at && sent.has(Date.parse(p.start)) ? { ...p, finished_at: p.end } : p));
    const hit = periodNow({ ...round, periods }, now);
    return { round, status: hit?.status ?? "unscheduled", period: hit?.period ?? null };
  }).sort((a, b) => ORDER[a.status] - ORDER[b.status] || a.round.title.localeCompare(b.round.title));
}

export function coversMachine(round: Round, machineId: string, lineId: string | null): boolean {
  if (round.machine_ids.includes(machineId)) return true;
  return round.machine_ids.length === 0 && round.line_id === lineId;
}

export function enqueue(q: QueuedRun[], item: QueuedRun): QueuedRun[] {
  return q.some((x) => x.run.client_id === item.run.client_id) ? q : [...q, item];
}

export function parseQueue(raw: string | null): QueuedRun[] {
  try {
    const v: unknown = JSON.parse(raw ?? "[]");
    return Array.isArray(v) ? (v as QueuedRun[]).filter((x) => typeof x?.run?.client_id === "string") : [];
  } catch { return []; }
}

export function applyResults(q: QueuedRun[], results: RunResult[], t: Translate = EN): QueuedRun[] {
  const by = new Map(results.map((r) => [r.client_id, r]));
  return q.flatMap((x) => {
    const r = by.get(x.run.client_id);
    if (!r) return [x];
    return r.status === "rejected" ? [{ ...x, status: "rejected" as const, error: r.error ?? t("run.not_accepted") }] : [];
  });
}

// ---- the template editor: rows <-> the controlled line-book table (the column keys store.rounds_rules reads) ----------

export interface TemplateRow {
  id: string; check: string; machine: string; area: string; type: "ok" | "reading" | "photo" | "choice";
  unit: string; min: string; max: string; choices: string; normal: string; good_photo: string;
}
export const COLUMNS: { key: Exclude<keyof TemplateRow, "id">; label: string }[] = [
  { key: "check", label: "Check" }, { key: "machine", label: "Machine" }, { key: "area", label: "Area" }, { key: "type", label: "Type" },
  { key: "unit", label: "Unit" }, { key: "min", label: "Min" }, { key: "max", label: "Max" }, { key: "choices", label: "Choices" },
  { key: "normal", label: "Normal choices" }, { key: "good_photo", label: "Photo of good" },
];
export const emptyRow = (): TemplateRow => ({ id: "", check: "", machine: "", area: "", type: "ok", unit: "", min: "", max: "", choices: "", normal: "", good_photo: "" });

export function rowsToContent(rows: TemplateRow[]) {
  return {
    columns: COLUMNS.map((c) => ({ ...c, unit: "" })),
    rows: rows.filter((r) => r.check.trim()).map((r, i) => ({ id: r.id || `cp${Date.now().toString(36)}${i}`, cells: Object.fromEntries(COLUMNS.map((c) => [c.key, String(r[c.key]).trim()])) })),
  };
}

export function contentToRows(content: { rows?: { id: string; cells: Record<string, string> }[] }): TemplateRow[] {
  return (content.rows ?? []).map((r) => ({ ...emptyRow(), ...r.cells, id: r.id } as TemplateRow));
}

export function rowProblem(r: TemplateRow): string | null {
  if (!r.check.trim()) return null;
  if (r.type === "reading") {
    const min = num(r.min), max = num(r.max);
    if ((r.min.trim() && min === null) || (r.max.trim() && max === null)) return "A limit must be a number";
    if (min === null && max === null) return "A reading needs a lower or an upper limit";
    if (min !== null && max !== null && min > max) return "The lower limit is above the upper limit";
  }
  if (r.type === "choice" && r.choices.split(",").filter((x) => x.trim()).length < 2) return "Give at least two choices, separated by commas";
  return null;
}

/** The same rows, read as checkpoints (the sample build; the server does this itself). */
export function toCheckpoints(rows: TemplateRow[], machines: { id: string; name: string }[]): Checkpoint[] {
  const list = (v: string) => v.split(",").map((x) => x.trim()).filter(Boolean);
  return rows.filter((r) => r.check.trim()).map((r) => {
    const m = machines.find((x) => x.name.toLowerCase() === r.machine.trim().toLowerCase());
    const choices = list(r.choices);
    const normal = list(r.normal).filter((x) => choices.includes(x));
    const type = r.type === "choice" && !choices.length ? "ok" : r.type;
    return { id: r.id, label: r.check.trim(), type, machine_id: m?.id ?? null, machine_name: m?.name ?? r.machine, area: r.area, unit: r.unit,
      min: num(r.min), max: num(r.max), choices, normal: normal.length ? normal : choices.slice(0, 1), good_photo: r.good_photo || null };
  });
}
