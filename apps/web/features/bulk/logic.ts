/**
 * Bulk without pain (brief 261): the pure rules behind the bulk edit preview, copy line to line and paste from Excel.
 * The server (store.bulk_rules) decides when signed in; these mirror it for the offline demo and for the words on screen,
 * so a preview reads the same either way. Nothing here reads or writes the plant.
 */
import { applyDraft, parseDraft, serializeDraft, SKIP, type Mapping } from "../pilot-ready/mapping";

export { applyDraft, parseDraft, serializeDraft, SKIP };
export type { Mapping };

export const MAX_ROWS = 200;
export const MAX_PASTE_ROWS = 500;
export const MAX_PASTE_CHARS = 200_000;
export const PREVIEW_ROWS = 10;

export interface FieldChange { field: string; before: unknown; after: unknown }
export interface RowPlan { id: string; label: string; changes: FieldChange[]; skipped?: string | null }
export interface Skipped { id: string; label: string; message: string }
export interface Summary { will_change: number; already: number; skipped: number }
export interface EditPlan { rows: RowPlan[]; skipped: Skipped[]; blocked: Record<string, string>; summary: Summary }

export const FIELD_LABEL: Record<string, string> = {
  interval_days: "Interval (days)", interval_hours: "Interval (operating hours)", owner: "Owner", criticality: "Criticality",
  assignee: "Assignee", due: "Due date", status: "Status", priority: "Priority", labels: "Tags",
};

/** A value in words: "every 30 days", "4 of 5", "Maria Gomez", "none". */
export function showValue(field: string, v: unknown): string {
  if (v === null || v === undefined || v === "" || (Array.isArray(v) && v.length === 0)) return "none";
  if (field === "interval_days") return `every ${v} day${v === 1 ? "" : "s"}`;
  if (field === "interval_hours") return `every ${v} operating hours`;
  if (field === "criticality") return `${v} of 5`;
  if (field === "owner") return Array.isArray(v) ? String(v[1]) : String(v);
  if (Array.isArray(v)) return v.map((x) => (Array.isArray(x) ? String(x[1]) : String(x))).join(", ");
  return String(v);
}
export const changeText = (c: FieldChange) => `${FIELD_LABEL[c.field] ?? c.field}: ${showValue(c.field, c.before)} → ${showValue(c.field, c.after)}`;

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
/** The one line above the preview. Says what will happen and what will not, in words. */
export function summaryText(s: Summary, noun: { one: string; many: string }): string {
  const parts = [`${plural(s.will_change, noun.one, noun.many)} will change`];
  if (s.already) parts.push(`${s.already} already ${s.already === 1 ? "is" : "are"} that way`);
  if (s.skipped) parts.push(`${s.skipped} will be left alone`);
  return parts.join(", ") + ".";
}
export const resultText = (changed: number, skipped: number, noun: { one: string; many: string }) =>
  `Changed ${plural(changed, noun.one, noun.many)}.${skipped ? ` ${skipped} left as ${skipped === 1 ? "it was" : "they were"}.` : ""}`;

// ---- offline planner (mirrors store.bulk_rules.plan_edit) ----------------------------------------------------------

export interface LocalRow { id: string; label: string; locked?: string | null; [field: string]: unknown }

const same = (a: unknown, b: unknown) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);

/** One change over many rows. A field the caller may not change (`blocked`) is left out for every row. */
export function planLocal(rows: LocalRow[], changes: Record<string, unknown>, blocked: Record<string, string> = {}): EditPlan {
  const live = Object.entries(changes).filter(([k]) => !(k in blocked));
  const plans: RowPlan[] = rows.map((r) => r.locked
    ? { id: r.id, label: r.label, changes: [], skipped: r.locked }
    : { id: r.id, label: r.label, changes: live.filter(([k, v]) => !same(r[k], v)).map(([k, v]) => ({ field: k, before: r[k] ?? null, after: v })) });
  return {
    rows: plans, blocked,
    skipped: plans.filter((p) => p.skipped).map((p) => ({ id: p.id, label: p.label, message: p.skipped as string })),
    summary: { will_change: plans.filter((p) => !p.skipped && p.changes.length).length, already: plans.filter((p) => !p.skipped && !p.changes.length).length, skipped: plans.filter((p) => p.skipped).length },
  };
}

/** Several one-field plans over the same rows (tickets run one batch per field) as one plan: each row lists every change. */
export function mergePlans(plans: EditPlan[]): EditPlan {
  const byId = new Map<string, RowPlan>();
  for (const p of plans) for (const r of p.rows) {
    const cur = byId.get(r.id);
    if (!cur) byId.set(r.id, { ...r, changes: [...r.changes] });
    else { cur.changes.push(...r.changes); cur.skipped = cur.skipped ?? r.skipped; }
  }
  const rows = [...byId.values()];
  const blocked = Object.assign({}, ...plans.map((p) => p.blocked));
  return {
    rows, blocked,
    skipped: rows.filter((r) => r.skipped).map((r) => ({ id: r.id, label: r.label, message: r.skipped as string })),
    summary: { will_change: rows.filter((r) => !r.skipped && r.changes.length).length, already: rows.filter((r) => !r.skipped && !r.changes.length).length, skipped: rows.filter((r) => r.skipped).length },
  };
}

// ---- copy line to line (mirrors store.bulk_rules.plan_pm_copy) ----------------------------------------------------

export type CopyKind = "pm_plan" | "round_checklist" | "stop_reasons";
export const COPY_LABEL: Record<CopyKind, { title: string; noun: { one: string; many: string } }> = {
  pm_plan: { title: "PM plan", noun: { one: "task", many: "tasks" } },
  round_checklist: { title: "Round checklists", noun: { one: "checkpoint", many: "checkpoints" } },
  stop_reasons: { title: "Stop reasons", noun: { one: "reason", many: "reasons" } },
};
export type CopyStatus = "new" | "differs" | "same" | "blocked";
export interface CopyItem { key: string; label: string; status: CopyStatus; changes: FieldChange[]; why?: string | null }
export const STATUS_WORDS: Record<CopyStatus, string> = { new: "Will be added", differs: "Will be changed", same: "Already the same", blocked: "Cannot be copied" };

export interface PmRow { id: string; machine_name: string; title: string; kind: string; interval_days: number | null; interval_hours: number | null }
const fold = (t: string) => t.toLowerCase().split(/\s+/).filter(Boolean).join(" ");

export function planPmCopy(src: PmRow[], dst: PmRow[], dstMachines: string[]): CopyItem[] {
  const have = new Map(dst.map((t) => [`${fold(t.machine_name)}|${fold(t.title)}`, t]));
  const machines = new Set(dstMachines.map(fold));
  return src.map((t): CopyItem => {
    const label = `${t.machine_name}: ${t.title}`;
    if (!machines.has(fold(t.machine_name))) return { key: t.id, label, status: "blocked", changes: [], why: `The other line has no machine called ${t.machine_name}.` };
    const cur = have.get(`${fold(t.machine_name)}|${fold(t.title)}`);
    if (!cur) return { key: t.id, label, status: "new", changes: [] };
    const changes = (["kind", "interval_days", "interval_hours"] as const).filter((f) => cur[f] !== t[f]).map((f) => ({ field: f, before: cur[f], after: t[f] }));
    return { key: t.id, label, status: changes.length ? "differs" : "same", changes };
  });
}
/** What "Copy" will do when nothing is picked: every new or differing item. Blocked and same never copy. */
export const copyable = (items: CopyItem[], picked: Set<string> | null) => items.filter((i) => (i.status === "new" || i.status === "differs") && (!picked || picked.has(i.key)));
export function copySummary(items: CopyItem[]): Record<CopyStatus, number> {
  const out: Record<CopyStatus, number> = { new: 0, differs: 0, same: 0, blocked: 0 };
  for (const i of items) out[i.status]++;
  return out;
}
export const copyText = (s: Record<CopyStatus, number>, noun: { one: string; many: string }) =>
  `${plural(s.new, "new " + noun.one, "new " + noun.many)}, ${s.differs} that differ, ${s.same} already the same${s.blocked ? `, ${s.blocked} that cannot go to that line` : ""}.`;

// ---- paste from Excel (mirrors store.bulk_rules.read_paste / guess_mapping) ---------------------------------------

export type PasteTarget = "pm" | "spares" | "machines";
export const PASTE_FIELDS: Record<PasteTarget, { key: string; label: string; required?: boolean; synonyms: string[] }[]> = {
  pm: [
    { key: "machine", label: "Machine", required: true, synonyms: ["machine", "equipment", "asset", "machine name", "equipment name"] },
    { key: "title", label: "Task", required: true, synonyms: ["title", "task", "pm", "pm task", "description", "job", "job plan", "task description"] },
    { key: "kind", label: "Kind", synonyms: ["kind", "type", "task type", "pm type"] },
    { key: "interval_days", label: "Interval (days)", synonyms: ["interval days", "interval (days)", "days", "frequency days", "frequency (days)", "interval", "every days", "every (days)", "every"] },
    { key: "interval_hours", label: "Interval (operating hours)", synonyms: ["interval hours", "interval (hours)", "hours", "operating hours"] },
    { key: "failure_mode", label: "Failure mode", synonyms: ["failure mode", "failure"] },
  ],
  spares: [
    { key: "catalog_number", label: "Catalog number", required: true, synonyms: ["catalog number", "catalog", "catalogue number", "part number", "part", "part no", "pn", "item"] },
    { key: "on_hand", label: "On hand", synonyms: ["on hand", "qty", "quantity", "stock", "on hand qty"] },
    { key: "min_qty", label: "Min", synonyms: ["min", "min qty", "minimum", "reorder point"] },
    { key: "max_qty", label: "Max", synonyms: ["max", "max qty", "maximum"] },
    { key: "bin", label: "Bin", synonyms: ["bin", "location", "shelf"] },
    { key: "unit_cost", label: "Unit cost", synonyms: ["unit cost", "cost", "price"] },
    { key: "lead_time_days", label: "Lead time (days)", synonyms: ["lead time", "lead time days", "lead time (days)"] },
    { key: "vendor", label: "Vendor", synonyms: ["vendor", "supplier", "manufacturer"] },
    { key: "description", label: "Description", synonyms: ["description", "name", "part description"] },
  ],
  machines: [
    { key: "name", label: "Name", required: true, synonyms: ["name", "machine", "machine name", "equipment", "asset", "asset name"] },
    { key: "criticality", label: "Criticality (1 to 5)", synonyms: ["criticality", "critical", "priority"] },
    { key: "category", label: "Category", synonyms: ["category", "type", "class"] },
    { key: "oem", label: "OEM", synonyms: ["oem", "manufacturer", "make", "vendor"] },
    { key: "model", label: "Model", synonyms: ["model", "model number"] },
    { key: "downtime_cost_per_hour", label: "Downtime cost per hour", synonyms: ["downtime cost", "downtime cost per hour", "cost per hour", "downtime $/h"] },
  ],
};
export const TARGET_LABEL: Record<PasteTarget, { title: string; noun: { one: string; many: string } }> = {
  pm: { title: "PM tasks", noun: { one: "PM task", many: "PM tasks" } },
  spares: { title: "Spares", noun: { one: "spare", many: "spares" } },
  machines: { title: "Machines", noun: { one: "machine", many: "machines" } },
};

export interface Pasted { headers: string[]; rows: string[][] }

/** Cells from a clipboard: Excel gives tabs (cells with a line break come quoted), a CSV gives commas. */
export function readPaste(text: string): Pasted | { error: string } {
  if (!text.trim()) return { error: "Paste the rows first, with the column headings on top." };
  if (text.length > MAX_PASTE_CHARS) return { error: `That is too much to paste at once (up to ${MAX_PASTE_CHARS / 1000} KB). Import the file instead.` };
  const t = text.replace(/^\uFEFF/, "");
  const delim = (t.split("\n", 1)[0] ?? "").includes("\t") ? "\t" : ",";
  const grid: string[][] = [];
  let row: string[] = [], cell = "", quoted = false;
  for (let i = 0; i < t.length; i++) {
    const c = t[i];
    if (quoted) { if (c === '"' && t[i + 1] === '"') { cell += '"'; i++; } else if (c === '"') quoted = false; else cell += c; }
    else if (c === '"' && cell === "") quoted = true;
    else if (c === delim) { row.push(cell.trim()); cell = ""; }
    else if (c === "\n" || c === "\r") {
      if (c === "\r" && t[i + 1] === "\n") i++;
      row.push(cell.trim()); cell = "";
      if (row.some((x) => x !== "")) grid.push(row);
      row = [];
    } else cell += c;
  }
  row.push(cell.trim());
  if (row.some((x) => x !== "")) grid.push(row);
  if (grid.length < 2) return { error: "Paste at least one row under the column headings." };
  if (grid.length - 1 > MAX_PASTE_ROWS) return { error: `Up to ${MAX_PASTE_ROWS} rows at a time; this has ${grid.length - 1}.` };
  return { headers: grid[0], rows: grid.slice(1) };
}

/** Header to field from the fixed synonym table. A heading it does not know is skipped, never guessed; one field has one column. */
export function guessMapping(target: PasteTarget, headers: string[]): Mapping {
  const lookup = new Map(PASTE_FIELDS[target].flatMap((f) => f.synonyms.map((s) => [fold(s), f.key] as const)));
  const out: Mapping = {}, used = new Set<string>();
  for (const h of headers) {
    let f = lookup.get(fold(h)) ?? SKIP;
    if (f !== SKIP && used.has(f)) f = SKIP;
    if (f !== SKIP) used.add(f);
    out[h] = f;
  }
  return out;
}

/** Errors by key: a column heading for a column problem, `required:<field>` for a field nobody feeds. Plain words. */
export function mappingProblems(target: PasteTarget, headers: string[], mapping: Mapping): Record<string, string> {
  const fields = PASTE_FIELDS[target];
  const known = new Set(fields.map((f) => f.key));
  const users = new Map<string, string[]>();
  const out: Record<string, string> = {};
  for (const h of headers) {
    const f = mapping[h] ?? SKIP;
    if (f === SKIP) continue;
    if (!known.has(f)) { out[h] = `"${f}" is not something ${TARGET_LABEL[target].title.toLowerCase()} can hold. Pick another field or skip this column.`; continue; }
    users.set(f, [...(users.get(f) ?? []), h]);
  }
  for (const [f, cols] of users) if (cols.length > 1) for (const c of cols)
    out[c] = `${fields.find((x) => x.key === f)?.label} is also fed by ${cols.filter((x) => x !== c).map((x) => `"${x}"`).join(" and ")}. One column per field.`;
  for (const f of fields) if (f.required && !users.has(f.key)) out[`required:${f.key}`] = `Pick a column for ${f.label}. Nothing can be pasted without it.`;
  return out;
}

export interface PastePreviewRow { n: number; cells: Record<string, string>; problems: string[] }
const KINDS = ["inspection", "lubrication", "cleaning", "adjustment", "calibration", "condition_check", "replacement", "overhaul", "other"];
const whole = (v: string, lo: number, hi: number) => { const n = Number(v.replace(/,/g, "")); return Number.isInteger(n) && n >= lo && n <= hi; };

/** The first rows as they will be stored, with each row's problems. `machines` are the names on the line (PM tasks). */
export function previewPaste(target: PasteTarget, p: Pasted, mapping: Mapping, machines: string[] = [], limit = PREVIEW_ROWS): PastePreviewRow[] {
  const known = new Set(machines.map(fold));
  return p.rows.slice(0, limit).map((r, i) => {
    const cells: Record<string, string> = {};
    p.headers.forEach((h, c) => { const f = mapping[h] ?? SKIP, v = (r[c] ?? "").trim(); if (f !== SKIP && v) cells[f] = v; });
    const problems: string[] = [];
    for (const f of PASTE_FIELDS[target]) if (f.required && !cells[f.key]) problems.push(`${f.label} is empty`);
    if (target === "pm") {
      if (cells.machine && !known.has(fold(cells.machine))) problems.push(`There is no machine called "${cells.machine}" on this line`);
      if (cells.kind && !KINDS.includes(fold(cells.kind).replace(/ /g, "_"))) problems.push(`"${cells.kind}" is not a task kind`);
      if (!cells.interval_days && !cells.interval_hours) problems.push("The task has no interval");
      if (cells.interval_days && !whole(cells.interval_days, 1, 3650)) problems.push(`Interval "${cells.interval_days}" is not 1 to 3650 days`);
      if (cells.interval_hours && !whole(cells.interval_hours, 1, 200000)) problems.push(`Hours "${cells.interval_hours}" is not 1 to 200000`);
    } else if (target === "machines") {
      if (cells.criticality && !whole(cells.criticality, 1, 5)) problems.push(`Criticality "${cells.criticality}" is not 1 to 5`);
      if (cells.name && known.has(fold(cells.name))) problems.push(`"${cells.name}" is already on this line`);
    } else {
      for (const k of ["on_hand", "min_qty", "max_qty", "lead_time_days"]) if (cells[k] && !whole(cells[k], 0, 10_000_000)) problems.push(`${PASTE_FIELDS.spares.find((f) => f.key === k)?.label} "${cells[k]}" is not a whole number`);
    }
    return { n: i + 1, cells, problems };
  });
}
export const pasteColumns = (target: PasteTarget, mapping: Mapping) => {
  const used = new Set(Object.values(mapping).filter(Boolean));
  return PASTE_FIELDS[target].filter((f) => used.has(f.key));
};
export const pasteText = (rowCount: number, bad: number, noun: { one: string; many: string }) =>
  bad ? `${plural(rowCount, "row", "rows")} pasted. ${bad} of the first ${PREVIEW_ROWS} ${bad === 1 ? "has" : "have"} a problem; those rows are set aside and listed, never guessed.`
    : `${plural(rowCount, "row", "rows")} pasted. The first ${Math.min(PREVIEW_ROWS, rowCount)} look right as ${noun.many}.`;
