/** Pure helpers for the "bring any table" screen (brief 145). No fetches, no React: unit-tested in logic.test.ts. */
import type {
  ColumnOrigin, TableImportColumn, TableImportField, TableImportPreview, TableImportReason, TableImportSummary,
} from "./types";

export const NOTES = "notes";
export const SKIP = "skip";

export const LOCALES: { value: string; label: string }[] = [
  { value: "en-US", label: "Month first: 11/02/2026 is Nov 2 (US)" },
  { value: "es-MX", label: "Day first: 02/11/2026 is Nov 2 (Mexico, Spain)" },
  { value: "en-GB", label: "Day first: 02/11/2026 is Nov 2 (UK)" },
  { value: "de-DE", label: "Day first: 02.11.2026 is Nov 2 (Germany)" },
];

/** How a column's field was decided, in plain words. AI is always labelled as needing review. */
export function originLabel(origin: ColumnOrigin): { text: string; tone: "neutral" | "info" | "accent" | "success" } {
  switch (origin) {
    case "saved": return { text: "Saved mapping", tone: "info" };
    case "header": return { text: "Rule: header", tone: "neutral" };
    case "values": return { text: "Rule: values", tone: "neutral" };
    case "ai": return { text: "AI suggestion · needs review", tone: "accent" };
    case "person": return { text: "You chose", tone: "success" };
    default: return { text: "Not placed: kept as a note", tone: "neutral" };
  }
}

/** A person's choices win over the proposal; their columns show as "You chose". */
export function applyEdits(columns: TableImportColumn[], edits: Record<string, string>): TableImportColumn[] {
  return columns.map((c) => (c.header in edits
    ? { ...c, field: edits[c.header], origin: "person" as const, reason: "chosen by a person" } : c));
}

/** header -> field for every column; unplaced columns are kept as notes, never dropped. */
export function mappingOf(columns: TableImportColumn[]): Record<string, string> {
  return Object.fromEntries(columns.map((c) => [c.header, c.field ?? NOTES]));
}

/** Field options for one column: every field of the target, then keep as note, then skip. */
export function fieldOptions(fields: TableImportField[]): { value: string; label: string }[] {
  return [
    ...fields.map((f) => ({ value: f.name, label: f.required ? `${f.label} (needed)` : f.label })),
    { value: NOTES, label: "Keep as note" },
    { value: SKIP, label: "Skip (not imported)" },
  ];
}

/** Fields used by more than one column (only notes and skip may repeat). */
export function duplicateFields(columns: TableImportColumn[]): string[] {
  const seen = new Map<string, number>();
  for (const c of columns) if (c.field && c.field !== NOTES && c.field !== SKIP) seen.set(c.field, (seen.get(c.field) ?? 0) + 1);
  return [...seen].filter(([, n]) => n > 1).map(([f]) => f).sort();
}

/** Why the import button is not ready yet, in order of what to fix; empty when it is. */
export function blockers(p: TableImportPreview, columns: TableImportColumn[], opts: { checked: boolean; idealCycle: number | null }): string[] {
  const out: string[] = [];
  const dup = duplicateFields(columns);
  if (dup.length) out.push(`Each field once: ${dup.join(", ")} is chosen for more than one column.`);
  if (p.missing.length) out.push(`Map a column to: ${p.missing.join("; ")}.`);
  if (p.needs.includes("ideal_cycle_seconds") && !opts.idealCycle) out.push("Give the ideal cycle time (seconds per part).");
  if (!p.no_questions && !opts.checked) out.push("Check each column and the preview, then tick the box.");
  return out;
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;
}

/** "5 rows will be imported; 2 skipped (1 the same values as an earlier row, 1 no end time ...)." */
export function summaryLine(s: TableImportSummary, done = false): string {
  const head = `${plural(s.imported, "row")} ${done ? "imported" : "will be imported"}`;
  if (!s.skipped) return `${head}; nothing skipped.`;
  const parts = s.reasons.map((r) => `${r.count} ${r.reason}`);
  return `${head}; ${s.skipped} skipped (${parts.join(", ")}).`;
}

/** "rows 7, 12, 13" (first 8, then "and N more"). */
export function rowsLabel(r: TableImportReason): string {
  const shown = r.rows.slice(0, 8).join(", ");
  const more = r.count - Math.min(r.rows.length, 8);
  return `${r.count === 1 ? "row" : "rows"} ${shown}${more > 0 ? ` and ${more} more` : ""}`;
}

/** Every row of a reason, "rows 3, 4, 9" (the API lists up to 200 per reason; the count is always complete). */
export function allRowsLabel(r: TableImportReason): string {
  const more = r.count - r.rows.length;
  return `${r.count === 1 ? "row" : "rows"} ${r.rows.join(", ")}${more > 0 ? ` and ${more} more` : ""}`;
}

/** Headers of columns that look like people's names (brief 171): the preview asks for personal data to be removed. */
export function personalDataColumns(columns: TableImportColumn[]): string[] {
  return columns.filter((c) => c.warnings.some((w) => /personal data/i.test(w))).map((c) => c.header);
}

/** Columns of the preview table for a target, in the order they are stored. */
export function previewColumns(target: TableImportPreview["target"]): { key: string; label: string; mono?: boolean }[] {
  const machine = { key: "machine", label: "Machine" };
  if (target === "work_orders") {
    return [{ key: "source_row", label: "Row" }, { key: "external_id", label: "Work order", mono: true },
      { key: "opened_at", label: "Opened" }, { key: "closed_at", label: "Closed" }, machine,
      { key: "failure_code", label: "Failure code", mono: true }, { key: "downtime_minutes", label: "Downtime (min)" },
      { key: "description", label: "Description" }];
  }
  if (target === "production") {
    return [{ key: "source_row", label: "Row" }, { key: "started_at", label: "Start" }, { key: "ended_at", label: "End" },
      { key: "shift", label: "Shift" }, machine, { key: "good", label: "Good" }, { key: "bad", label: "Bad" }];
  }
  return [{ key: "source_row", label: "Row" }, { key: "started_at", label: "Start" }, { key: "ended_at", label: "End" },
    { key: "minutes", label: "Minutes" }, machine, { key: "fault_code", label: "Fault code", mono: true },
    { key: "reason_text", label: "Reason and notes" }];
}

/** A stored value for display: ISO times as "2026-11-02 06:10", the machine as matched or as written. */
export function cell(row: Record<string, unknown>, key: string): string {
  if (key === "machine") {
    const m = row.machine as string | null;
    const raw = row.machine_raw as string | null;
    if (m) return m;
    return raw ? `${raw} (not matched yet)` : "-";
  }
  const v = row[key];
  if (v === null || v === undefined || v === "") return "-";
  if (typeof v === "string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d/.test(v)) return v.slice(0, 16).replace("T", " ");
  if (typeof v === "boolean") return v ? "yes" : "no";
  return String(v);
}

export function savedNote(p: TableImportPreview): string | null {
  const s = p.saved;
  if (s.status === "reused") {
    return `Same columns as the last import of "${s.source_name}" (confirmed ${s.confirmed_at?.slice(0, 10)}). Nothing to confirm.`;
  }
  if (s.status === "changed") {
    const bits = [s.added_headers.length ? `new: ${s.added_headers.join(", ")}` : "",
      s.removed_headers.length ? `gone: ${s.removed_headers.join(", ")}` : ""].filter(Boolean).join("; ");
    return `The columns changed since the last import of "${s.source_name}"${bits ? ` (${bits})` : ""}. Confirm them again.`;
  }
  return null;
}
