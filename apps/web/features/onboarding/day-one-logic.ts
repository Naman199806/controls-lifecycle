/** Pure helpers for the day-one report (brief 118). Display only: every number comes from the API
 *  (rules.line_health, rules.repeat_faults, parser.messy). */
import type { DayOne, FaultBasis, FileSummary, NameMatch, Suggestion } from "./day-one-types";
import { hours } from "./pilot-logic";

export const BASIS_LABEL: Record<FaultBasis, string> = {
  failure_code: "Failure code",
  fault_code_in_text: "Code in the text",
  failure_code_map: "Your failure code",
  description: "Same wording",
};

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** "Read 14 rows from row 5: skipped 7 title / total rows and 1 duplicate; 9 cells filled from merged cells." */
export function readSummary(f: FileSummary): string {
  const rows = f.rows_read ?? f.rows_used + f.rows_left_out;
  const parts = [`Read ${plural(rows, "row", "rows")} from the header on row ${f.header_row}${f.sheet ? ` of sheet "${f.sheet}"` : ""}`];
  const skipped: string[] = [];
  if (f.junk_rows) skipped.push(plural(f.junk_rows, "title, blank or total row", "title, blank or total rows"));
  if (f.duplicate_rows) skipped.push(plural(f.duplicate_rows, "duplicate", "duplicates"));
  if (skipped.length) parts.push(`skipped ${skipped.join(" and ")}`);
  if (f.merged_cells) parts.push(`filled ${plural(f.merged_cells, "merged cell", "merged cells")}`);
  if (f.rows_left_out) parts.push(`left out ${plural(f.rows_left_out, "row", "rows")} with no date or part number`);
  return parts.join("; ") + ".";
}

const RULE_LABEL: Record<string, string> = {
  iso: "ISO", month_first: "month first", day_first: "day first", month_name: "with month names",
  excel_serial: "Excel serial numbers", datetime: "Excel dates", unit_in_cell: "unit in the cell",
  column_unit: "unit from the header", h_mm: "h:mm",
};

/** "Dates: 17 month first, 3 with month names, 2 ISO, 2 Excel serial numbers." (most first) */
export function rulesLine(title: string, rules: Record<string, number> | undefined): string | null {
  const e = Object.entries(rules ?? {}).filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  if (e.length === 0) return null;
  return `${title}: ${e.map(([k, n]) => `${n} ${RULE_LABEL[k] ?? k}`).join(", ")}.`;
}

/** What a person picks from for a review item: the candidates first, then every other machine of the line. */
export function machineChoices(m: NameMatch, machines: { id: string; name: string }[]): { id: string; label: string }[] {
  const seen = new Set<string>();
  const out: { id: string; label: string }[] = [];
  for (const c of m.candidates) {
    seen.add(c.machine_id);
    out.push({ id: c.machine_id, label: `${c.machine} (match ${Math.round(c.score * 100)}%)` });
  }
  for (const x of [...machines].sort((a, b) => a.name.localeCompare(b.name))) {
    if (!seen.has(x.id)) out.push({ id: x.id, label: x.name });
  }
  return out;
}

/** The day-one headline tiles. */
export function tiles(d: DayOne): { label: string; value: string | number; hint: string; tone?: "danger" }[] {
  return [
    { label: "Discontinued / End of Life", value: d.parts.installed, hint: `${d.parts.unknown} not researched yet` },
    { label: "With no spare", value: d.parts.checked ? (d.parts.no_spare ?? 0) : "Not checked", hint: "No usable spare on the shelf", tone: "danger" },
    { label: `Repeat faults (${d.faults.window_days} days)`, value: d.faults.rows.length, hint: `${hours(d.faults.total_hours)} hours lost` },
    { label: "Machine names to check", value: d.machines_review.length, hint: `${d.machines_applied.length} matched on their own` },
  ];
}

/** Code a person confirms: their edit when they made one, else the suggestion. Upper case, spaces to dashes. */
export function codeToConfirm(s: Suggestion, edit: string | undefined): string {
  const v = (edit ?? s.code).trim().toUpperCase().replace(/\s+/g, "-");
  return v || s.code;
}

export const ACCEPTS = ".csv,.xlsx";
