/** Import column mapping for the pilot templates (brief 254): parse a file's first lines, check the mapping column by
 *  column, and show the first rows exactly as they would import. Pure; nothing here reads or writes the plant. */
import type { ImportSource, ImportTarget } from "./types";

export const PREVIEW_ROWS = 10;
export const SKIP = "";
/** Fields a file column can feed, per target. "notes" keeps the column's text as a note and may be used by many columns. */
export const FIELDS: Record<ImportTarget, { key: string; label: string; required?: boolean; kind?: "date" | "number" }[]> = {
  stops: [
    { key: "machine", label: "Machine", required: true }, { key: "start", label: "Start time", required: true, kind: "date" },
    { key: "end", label: "End time", kind: "date" }, { key: "date", label: "Date", kind: "date" },
    { key: "duration", label: "Duration (seconds)", kind: "number" }, { key: "fault_code", label: "Fault code" },
    { key: "reason", label: "Reason" }, { key: "shift", label: "Shift" }, { key: "planned", label: "Planned" }, { key: "notes", label: "Note" },
  ],
  lines: [
    { key: "station", label: "Station", required: true }, { key: "machine", label: "Machine", required: true },
    { key: "vendor", label: "Vendor" }, { key: "model", label: "Model" }, { key: "category", label: "Category" },
    { key: "catalog_number", label: "Catalog number" }, { key: "serial", label: "Serial number" },
    { key: "install_year", label: "Install year", kind: "number" }, { key: "criticality_class", label: "Criticality (A, B or C)" },
    { key: "bottleneck", label: "Bottleneck (yes or no)" },
  ],
  people: [
    { key: "name", label: "Name", required: true }, { key: "email", label: "Email", required: true },
    { key: "title", label: "Job title" }, { key: "department", label: "Department" },
  ],
  stop_reasons: [
    { key: "label", label: "Reason", required: true }, { key: "code", label: "Code" }, { key: "category", label: "Category" },
  ],
  work_orders: [
    { key: "external_id", label: "Work order ID" }, { key: "description", label: "Description", required: true },
    { key: "machine", label: "Machine" }, { key: "type", label: "Type" }, { key: "opened_at", label: "Opened", required: true, kind: "date" },
    { key: "closed_at", label: "Closed", kind: "date" }, { key: "downtime", label: "Downtime (hours)", kind: "number" },
    { key: "failure_code", label: "Failure code" }, { key: "notes", label: "Note" },
  ],
};
const NOUN: Record<ImportTarget, string> = { stops: "a stop", work_orders: "a work order", lines: "a machine", people: "a person", stop_reasons: "a stop reason" };
export const fieldLabel = (target: ImportTarget, key: string) => FIELDS[target].find((f) => f.key === key)?.label ?? key;

export interface ParsedFile { headers: string[]; rows: string[][]; truncated: boolean }

/** A small CSV reader: quoted fields, doubled quotes, CRLF. Reads at most `maxRows` rows (the preview needs ten, the count needs more). */
export function parseCsv(text: string, maxRows = 5000): ParsedFile {
  const rows: string[][] = [];
  let row: string[] = [], cell = "", quoted = false, truncated = false;
  const t = text.replace(/^\uFEFF/, "");
  for (let i = 0; i < t.length; i++) {
    const c = t[i];
    if (quoted) {
      if (c === '"' && t[i + 1] === '"') { cell += '"'; i++; } else if (c === '"') quoted = false; else cell += c;
    } else if (c === '"') quoted = true;
    else if (c === ",") { row.push(cell); cell = ""; }
    else if (c === "\n" || c === "\r") {
      if (c === "\r" && t[i + 1] === "\n") i++;
      row.push(cell); cell = "";
      if (row.some((x) => x.trim() !== "")) rows.push(row);
      row = [];
      if (rows.length > maxRows) { truncated = true; break; }
    } else cell += c;
  }
  if (!truncated && (cell !== "" || row.length)) { row.push(cell); if (row.some((x) => x.trim() !== "")) rows.push(row); }
  const [head = [], ...body] = rows;
  return { headers: head.map((h) => h.trim()), rows: body.slice(0, maxRows), truncated };
}

export type Mapping = Record<string, string>;

/** The template's mapping laid over this file's headers (case and spacing ignored). A column the template does not know is skipped, not guessed. */
export function initialMapping(t: ImportSource, headers: string[]): Mapping {
  const fold = (h: string) => h.trim().toLowerCase().replace(/\s+/g, " ");
  const known = new Map(Object.entries(t.mapping).map(([h, f]) => [fold(h), f]));
  const out: Mapping = {};
  for (const h of headers) out[h] = known.get(fold(h)) ?? SKIP;
  return out;
}

/** Errors by key: a column header for a column problem, `required:<field>` for a field nobody feeds. Plain words. */
export function mappingErrors(target: ImportTarget, headers: string[], mapping: Mapping): Record<string, string> {
  const out: Record<string, string> = {};
  const fields = FIELDS[target];
  const known = new Set(fields.map((f) => f.key));
  const users = new Map<string, string[]>();
  for (const h of headers) {
    const f = mapping[h] ?? SKIP;
    if (f === SKIP) continue;
    if (!known.has(f)) { out[h] = `"${f}" is not something ${NOUN[target]} can hold. Pick another field or skip this column.`; continue; }
    if (f !== "notes") users.set(f, [...(users.get(f) ?? []), h]);
  }
  for (const [f, cols] of users) {
    if (cols.length > 1) for (const c of cols) out[c] = `${fieldLabel(target, f)} is also fed by ${cols.filter((x) => x !== c).map((x) => `"${x}"`).join(" and ")}. One column per field.`;
  }
  for (const f of fields) if (f.required && !users.has(f.key)) out[`required:${f.key}`] = `Pick a column for ${f.label}. Nothing can import without it.`;
  return out;
}
/** Column errors first (in file order), then the missing required fields. */
export const errorOrder = (target: ImportTarget, headers: string[]) => [...headers, ...FIELDS[target].filter((f) => f.required).map((f) => `required:${f.key}`)];

export interface PreviewRow { n: number; cells: Record<string, string>; problems: string[] }

/** The first rows as they will import: each field gets its column's text; "notes" columns join as "Header: value". Problems are per row, not hidden. */
export function previewImport(target: ImportTarget, file: ParsedFile, mapping: Mapping, limit = PREVIEW_ROWS): PreviewRow[] {
  const fields = FIELDS[target];
  return file.rows.slice(0, limit).map((r, i) => {
    const cells: Record<string, string> = {};
    const notes: string[] = [];
    file.headers.forEach((h, c) => {
      const f = mapping[h] ?? SKIP, v = (r[c] ?? "").trim();
      if (f === SKIP || !v) return;
      if (f === "notes") notes.push(`${h}: ${v}`); else cells[f] = v;
    });
    if (notes.length) cells.notes = notes.join("; ");
    const problems: string[] = [];
    for (const f of fields) {
      const v = cells[f.key];
      if (!v) { if (f.required) problems.push(`${f.label} is empty`); continue; }
      if (f.kind === "date" && Number.isNaN(Date.parse(v))) problems.push(`${f.label} "${v}" is not a date`);
      if (f.kind === "number" && !Number.isFinite(Number(v))) problems.push(`${f.label} "${v}" is not a number`);
    }
    return { n: i + 1, cells, problems };
  });
}
export const previewColumns = (target: ImportTarget, mapping: Mapping): { key: string; label: string }[] => {
  const used = new Set(Object.values(mapping).filter(Boolean));
  return FIELDS[target].filter((f) => used.has(f.key)).map(({ key, label }) => ({ key, label }));
};

/** What the Confirm button says, in words. */
export function importSummary(rowCount: number, truncated: boolean, problems: number): string {
  const n = `${rowCount}${truncated ? "+" : ""} row${rowCount === 1 ? "" : "s"}`;
  return problems ? `${n} in the file. ${problems} of the first ${PREVIEW_ROWS} ${problems === 1 ? "has" : "have"} a problem; they would be set aside, not guessed.` : `${n} in the file. The first ${Math.min(PREVIEW_ROWS, rowCount)} look right.`;
}

/** The draft: only the mapping (header to field) and the template. No file contents are kept. */
export const serializeDraft = (templateKey: string, mapping: Mapping) => JSON.stringify({ template: templateKey, mapping });
export function parseDraft(raw: string): Mapping | null {
  try { const d = JSON.parse(raw) as { mapping?: Mapping }; return d.mapping && typeof d.mapping === "object" ? d.mapping : null; } catch { return null; }
}
/** A draft laid over this file: only columns the file has; anything new in the file stays as the template had it. */
export function applyDraft(base: Mapping, draft: Mapping): Mapping {
  const out = { ...base };
  for (const h of Object.keys(base)) if (typeof draft[h] === "string") out[h] = draft[h];
  return out;
}
