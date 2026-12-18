/**
 * Bulk without pain (brief 261), the web side of the bulk routes. Signed in, the server plans and writes (store.bulk):
 * a preview and the real change come from the same code. With no API configured the offline sample data is changed in
 * memory so the page can be tried; what needs the rules or a file says so.
 */
import { api, API_CONFIGURED } from "@/lib/api";
import { listMachines, demoSetCriticality } from "@/features/plants/api";
import { demoEditTasks, listTasks, OFFLINE } from "@/features/pm/api";
import {
  copySummary, planLocal, planPmCopy, readPaste, previewPaste, mappingProblems, guessMapping,
  type CopyItem, type CopyKind, type CopyStatus, type EditPlan, type FieldChange, type LocalRow, type Mapping, type PasteTarget,
  type Skipped, type Summary,
} from "./logic";

const enc = encodeURIComponent;

export type EditEntity = "pm_task" | "machine";
export interface Person { user_id: string; name: string }
/** What a person chose to change. A key that is absent is left alone; `owner: null` clears it. */
export interface EditValues { interval_days?: number; interval_hours?: number; owner?: Person | null; criticality?: number }
export interface ApplyResult { changed: number; skipped: Skipped[]; undo: (() => Promise<string>) | null }

interface ApiEdit {
  preview: boolean; summary: Summary; skipped: Skipped[]; blocked_fields: Record<string, string>; batch_id: string | null; changed: number;
  rows: { id: string; label: string; changes: FieldChange[]; skipped: string | null }[];
}
interface ApiUndo { changed: number; skipped: Skipped[] }

const route = (entity: EditEntity, lineId: string) => `/lines/${enc(lineId)}/bulk/${entity === "pm_task" ? "pm-tasks" : "machines"}`;
function body(entity: EditEntity, ids: string[], v: EditValues, preview: boolean) {
  if (entity === "machine") return { ids, criticality: v.criticality, preview };
  return { ids, interval_days: v.interval_days, interval_hours: v.interval_hours, owner: v.owner ?? undefined, clear_owner: v.owner === null, preview };
}
const toPlan = (r: ApiEdit): EditPlan => ({
  rows: r.rows.map((x) => ({ id: x.id, label: x.label, changes: x.changes, skipped: x.skipped })),
  skipped: r.skipped, blocked: r.blocked_fields, summary: r.summary,
});
/** The values as the planner compares them (an owner is [id, name]). */
const asPlanned = (v: EditValues): Record<string, unknown> => Object.fromEntries(Object.entries(v).map(([k, x]) => [k, k === "owner" && x ? [(x as Person).user_id, (x as Person).name] : x]));

/** Rows of this line as the offline planner sees them. */
export async function offlineRows(entity: EditEntity, lineId: string, ids: string[]): Promise<LocalRow[]> {
  if (entity === "machine") {
    return (await listMachines(lineId)).filter((m) => ids.includes(m.id)).map((m) => ({ id: m.id, label: m.name, criticality: m.criticality }));
  }
  return (await listTasks(lineId)).filter((t) => ids.includes(t.id)).map((t) => ({
    id: t.id, label: `${t.machine_name}: ${t.title}`, interval_days: t.interval_days, interval_hours: t.interval_hours,
    owner: t.owner ? [t.owner.user_id, t.owner.name] : null,
    locked: t.status === "retired" ? "A retired task is not edited." : t.status === "rejected" ? "A rejected task is not edited." : null,
  }));
}

export async function previewEdit(entity: EditEntity, lineId: string, ids: string[], v: EditValues): Promise<EditPlan> {
  if (!API_CONFIGURED) return planLocal(await offlineRows(entity, lineId, ids), asPlanned(v));
  return toPlan(await api.post<ApiEdit>(route(entity, lineId), { body: body(entity, ids, v, true) }));
}

const same = (a: unknown, b: unknown) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);

async function offlineWrite(entity: EditEntity, ids: string[], values: Record<string, unknown>) {
  if (entity === "machine") { await demoSetCriticality(ids, values.criticality as number); return; }
  const owner = "owner" in values ? (values.owner ? { user_id: (values.owner as string[])[0], name: (values.owner as string[])[1] } : null) : undefined;
  demoEditTasks(ids, {
    ...("interval_days" in values ? { interval_days: values.interval_days as number | null } : {}),
    ...("interval_hours" in values ? { interval_hours: values.interval_hours as number | null } : {}),
    ...(owner !== undefined ? { owner } : {}),
  });
}

export async function applyEdit(entity: EditEntity, lineId: string, ids: string[], v: EditValues, noun: string): Promise<ApplyResult> {
  if (API_CONFIGURED) {
    const r = await api.post<ApiEdit>(route(entity, lineId), { body: body(entity, ids, v, false) });
    return {
      changed: r.changed, skipped: r.skipped,
      undo: r.batch_id ? async () => {
        const u = await api.post<ApiUndo>(`/bulk/${enc(r.batch_id as string)}/undo`, { body: {} });
        return `Undone on ${u.changed} ${noun}.${u.skipped.length ? ` ${u.skipped[0].message}` : ""}`;
      } : null,
    };
  }
  const plan = planLocal(await offlineRows(entity, lineId, ids), asPlanned(v));
  const done = plan.rows.filter((r) => !r.skipped && r.changes.length);
  for (const r of done) await offlineWrite(entity, [r.id], Object.fromEntries(r.changes.map((c) => [c.field, c.after])));
  return {
    changed: done.length, skipped: plan.skipped,
    undo: done.length ? async () => {
      const now = new Map((await offlineRows(entity, lineId, done.map((r) => r.id))).map((r) => [r.id, r]));
      let back = 0, left = 0;
      for (const r of done) {
        const cur = now.get(r.id);
        if (!cur || r.changes.some((c) => !same(cur[c.field], c.after))) { left++; continue; }   // changed since: left alone
        await offlineWrite(entity, [r.id], Object.fromEntries(r.changes.map((c) => [c.field, c.before])));
        back++;
      }
      return `Undone on ${back} ${noun}.${left ? ` ${left} changed since, so left as they are.` : ""}`;
    } : null,
  };
}

// ---- copy line to line ----------------------------------------------------------------------------------------------

export interface CopyPlan { items: CopyItem[]; summary: Record<CopyStatus, number>; how: "direct" | "change_request"; note: string | null }
interface ApiCopy { preview: boolean; how: "direct" | "change_request"; note: string | null; summary: Record<CopyStatus, number>; items: CopyItem[]; copied: number; skipped: { label: string; message: string }[]; change_ref: string | null }

export async function previewCopy(kind: CopyKind, fromLine: string, toLine: string): Promise<CopyPlan> {
  if (API_CONFIGURED) {
    const r = await api.post<ApiCopy>("/bulk/copy-line", { body: { kind, from_line_id: fromLine, to_line_id: toLine, preview: true } });
    return { items: r.items, summary: r.summary, how: r.how, note: r.note };
  }
  if (kind !== "pm_plan") throw new Error(OFFLINE);
  const [src, dst, machines] = await Promise.all([listTasks(fromLine), listTasks(toLine), listMachines(toLine)]);
  const rows = (ts: typeof src) => ts.filter((t) => t.status === "active").map((t) => ({ id: t.id, machine_name: t.machine_name ?? "", title: t.title, kind: t.kind, interval_days: t.interval_days, interval_hours: t.interval_hours }));
  const items = planPmCopy(rows(src), rows(dst), machines.map((m) => m.name));
  return { items, summary: copySummary(items), how: "direct", note: null };
}

export interface CopyResult { copied: number; how: "direct" | "change_request"; changeRef: string | null; skipped: { label: string; message: string }[] }
export async function runCopy(kind: CopyKind, fromLine: string, toLine: string, keys: string[] | null): Promise<CopyResult> {
  if (!API_CONFIGURED) throw new Error(OFFLINE);   // the sample data shows the comparison; copying needs the API
  const r = await api.post<ApiCopy>("/bulk/copy-line", { body: { kind, from_line_id: fromLine, to_line_id: toLine, keys, preview: false } });
  return { copied: r.copied, how: r.how, changeRef: r.change_ref, skipped: r.skipped };
}

// ---- paste from Excel -----------------------------------------------------------------------------------------------

export interface PasteResult {
  headers: string[]; mapping: Mapping; problems: string[]; rowCount: number; wouldAdd: number; wouldUpdate: number; written: number;
  good: { row: number; label: string; action: "add" | "update" }[]; rejected: { row: number; message: string }[];
}
interface ApiPaste {
  headers: string[]; mapping: Mapping; problems: string[]; row_count: number; would_add: number; would_update: number; written: number;
  good: PasteResult["good"]; rejected: PasteResult["rejected"];
}

/** Preview (nothing stored) or import the pasted rows. `machines` are the line's machine names (offline check). */
export async function pasteRows(target: PasteTarget, scopeId: string, text: string, mapping: Mapping | null, preview: boolean): Promise<PasteResult> {
  if (API_CONFIGURED) {
    const r = await api.post<ApiPaste>("/bulk/paste", { body: { target, scope_id: scopeId, text, mapping: mapping ?? undefined, preview } });
    return { headers: r.headers, mapping: r.mapping, problems: r.problems, rowCount: r.row_count, wouldAdd: r.would_add, wouldUpdate: r.would_update, written: r.written, good: r.good, rejected: r.rejected };
  }
  const p = readPaste(text);
  if ("error" in p) throw new Error(p.error);
  const map = mapping ?? guessMapping(target, p.headers);
  const problems = Object.values(mappingProblems(target, p.headers, map));
  const names = target === "spares" ? [] : (await listMachines(scopeId)).map((m) => m.name);
  const rows = problems.length ? [] : previewPaste(target, p, map, names, p.rows.length);
  const good = rows.filter((r) => !r.problems.length);
  const base: PasteResult = {
    headers: p.headers, mapping: map, problems, rowCount: p.rows.length, wouldAdd: good.length, wouldUpdate: 0, written: 0,
    good: good.map((r) => ({ row: r.n, label: r.cells.name ?? r.cells.title ?? r.cells.catalog_number ?? `Row ${r.n}`, action: "add" as const })),
    rejected: rows.filter((r) => r.problems.length).map((r) => ({ row: r.n, message: r.problems.join("; ") })),
  };
  if (preview || problems.length) return base;
  throw new Error(OFFLINE);   // storing a pasted PM task or spare needs the API; the preview above works offline
}
