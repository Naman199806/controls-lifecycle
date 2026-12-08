/** Migration center (brief 105): pure helpers for labels, the mapping editor, reports and next steps. No I/O. */
import type {
  DryRunReport, MappingResult, MatchedBy, Method, MigrationProgress, MigrationStep, OpenIssue, Reconciliation,
  SourceCard, SourceGroup,
} from "./center-types";

export const GROUP_ORDER: SourceGroup[] = ["cmms", "spreadsheet", "sql", "mes", "historian", "projects", "manuals"];
export const GROUP_LABEL: Record<SourceGroup, string> = {
  cmms: "Maintenance system (CMMS)", spreadsheet: "Spreadsheets and Access", sql: "SQL database (Power BI)",
  mes: "MES", historian: "Historian", projects: "PLC, robot and HMI projects", manuals: "Manuals",
};
export const METHOD_LABEL: Record<Method, string> = {
  file_export: "File export", read_only_api: "Read-only API", read_only_sql: "Read-only SQL", folder: "Watched folder",
};
export const ENTITY_LABEL: Record<string, string> = {
  assets: "Assets", work_orders: "Work orders", downtime: "Downtime", production: "Production counts",
  process: "Process data", devices: "Devices and logic", documents: "Manuals",
};
export const ISSUE_LABEL: Record<OpenIssue["kind"], string> = {
  rejected_rows: "Rejected rows", duplicates: "Possible duplicates", unmatched_machines: "Unmatched machines",
  missing_in_racklore: "Missing in Racklore",
};
export const MATCHED_BY_LABEL: Record<MatchedBy, string> = {
  importer_profile: "Export profile", source_profile: "Source profile", synonym: "Header name", template: "Saved template",
};
export const STEP_LABEL: Record<MigrationStep["kind"], string> = {
  map: "Mapping saved", dry_run: "Dry run", import: "Import", resync: "Re-sync", phase: "Phase", cutover: "Cut-over checklist",
};

/** Cut-over checklist options; mirror store.migrations_plan MOVE_FIRST / STAYS_IN_SOURCE. */
export const MOVE_FIRST: { key: string; label: string }[] = [
  { key: "troubleshooting", label: "Troubleshooting" }, { key: "incidents", label: "Incidents" },
  { key: "shift_report", label: "Shift report" }, { key: "spares", label: "Spares" },
  { key: "pm_insights", label: "PM insights" }, { key: "walkdowns", label: "Walkdowns" }, { key: "kpis", label: "Line KPIs" },
];
export const STAYS_IN_SOURCE: { key: string; label: string }[] = [
  { key: "work_order_execution", label: "Work order execution" }, { key: "pm_scheduling", label: "PM scheduling" },
  { key: "purchasing", label: "Purchasing" }, { key: "inventory", label: "Inventory" },
  { key: "asset_master", label: "Asset master" },
];

const FIELD_LABEL: Record<string, string> = {
  external_id: "Record id", description: "Name or description", manufacturer: "Manufacturer", model: "Model",
  serial: "Serial number", location: "Location / line", parent: "Parent asset", criticality: "Criticality",
  install_year: "Install year", category: "Category", opened_at: "Opened", closed_at: "Closed",
  asset_ref: "Asset", part_ref: "Part number", failure_code: "Failure code", downtime_minutes: "Downtime (min)",
  downtime_hours: "Downtime (h)", type: "Work type", start: "Start", end: "End", duration_minutes: "Duration (min)",
  machine_ref: "Machine", line_ref: "Line", reason_code: "Reason code", reason_text: "Reason", planned: "Planned flag",
  date: "Date", shift: "Shift", shift_minutes: "Shift length (min)", good: "Good count", scrap: "Scrap count",
  total: "Total count", ideal_cycle_seconds: "Ideal cycle (s)", ideal_rate_per_hour: "Rated speed (/h)",
  timestamp: "Timestamp", tag: "Tag", value: "Value", unit: "Unit",
};

export function fieldLabel(field: string): string {
  return FIELD_LABEL[field] ?? field.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
}

export function entityLabel(entity: string | null | undefined): string {
  return entity ? ENTITY_LABEL[entity] ?? fieldLabel(entity) : "";
}

export function groupSources(cards: SourceCard[]): { group: SourceGroup; label: string; cards: SourceCard[] }[] {
  return GROUP_ORDER.map((g) => ({ group: g, label: GROUP_LABEL[g], cards: cards.filter((c) => c.group === g) }))
    .filter((g) => g.cards.length > 0);
}

export interface MappingRow {
  field: string;
  label: string;
  header: string;
  how: MatchedBy | null;
  missing: boolean;
}

/** One editor row per field the importer knows, in its order; missing required groups are flagged. */
export function mappingRows(m: Pick<MappingResult, "fields" | "column_map" | "matched_by" | "missing">,
  edited?: Record<string, string>): MappingRow[] {
  const map = edited ?? m.column_map;
  const unmet = m.missing.filter((group) => !group.some((f) => map[f]));
  return m.fields.map((field) => ({
    field, label: fieldLabel(field), header: map[field] ?? "",
    how: edited && edited[field] !== m.column_map[field] ? "template" : (m.matched_by[field] ?? null),
    missing: !map[field] && unmet.some((group) => group.includes(field)),
  }));
}

/** Set one field's header; a header feeds one field only, so it is taken off any other field. "" clears. */
export function setMapping(map: Record<string, string>, field: string, header: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [f, h] of Object.entries(map)) if (f !== field && !(header && h === header)) out[f] = h;
  if (header) out[field] = header;
  return out;
}

/** Required groups still unmet after edits. */
export function stillMissing(m: Pick<MappingResult, "missing">, map: Record<string, string>): string[][] {
  return m.missing.filter((group) => !group.some((f) => map[f]));
}

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export function dryRunHeadline(r: DryRunReport): string {
  if (!r.importable) return `${r.valid_rows} of ${r.total_rows} rows readable; import this per machine`;
  return `${r.valid_rows} of ${r.total_rows} rows ready: ${r.will_create} new, ${plural(r.will_update, "update")}`;
}

export function dryRunTone(r: DryRunReport): "success" | "warning" {
  return r.rejected.length || r.duplicates.length || r.unmatched.length ? "warning" : "success";
}

export function problemCounts(r: DryRunReport): { label: string; count: number }[] {
  return [
    { label: "Rejected rows", count: r.rejected.length },
    { label: "Possible duplicates", count: r.duplicates.length },
    { label: "Unmatched machines", count: r.unmatched.length },
  ];
}

export function duplicateText(d: Record<string, unknown>): string {
  const by = String(d.by ?? "");
  const value = String(d.value ?? "");
  const against = d.against === "existing" ? "a machine already in Racklore" : `row ${String(d.other_row ?? "?")}`;
  return `Same ${by === "key" ? "record" : by} "${value}" as ${against}`;
}

export function reconciliationText(r: Reconciliation): string {
  if (r.in_sync) return `In sync: ${r.matched} of ${r.source_count} records match`;
  const recent = r.recent_missing.length ? ` (${r.recent_missing.length} from the last ${r.recent_days} days)` : "";
  return `${plural(r.missing.length, "record")} in the source missing in Racklore${recent}`;
}

export function stepTitle(s: MigrationStep): string {
  const parts = [STEP_LABEL[s.kind]];
  if (s.kind === "phase") parts.push(`${String(s.report.from ?? "")} to ${String(s.report.to ?? "")}`.replace(/_/g, " "));
  if (s.entity) parts.push(entityLabel(s.entity).toLowerCase());
  const rows = s.counts.total_rows;
  if (typeof rows === "number") parts.push(plural(rows, "row"));
  return parts.join(" · ");
}

/** The one thing to do next, in plain words. */
export function nextAction(p: MigrationProgress): string {
  const done = p.steps_done;
  switch (p.project.phase) {
    case "discover":
      return done.dry_run ? "Dry run done. Move to the line pilot and import." : "Upload an export and run a dry run. Nothing is written.";
    case "line_pilot":
      return done.import ? "Data imported. Start the parallel run to keep it current." : "Import the dry-run file through the existing importers.";
    case "parallel_run":
      return done.resync ? "Keep re-syncing until reconciliation stays clean, then expand to other lines." : "Re-sync the latest export to reconcile.";
    case "expand":
      return "Start a project for the next line; your saved mapping is reused.";
    default:
      return p.project.cutover?.signed_off_at ? "Cut-over signed off. Nothing was deleted or written back." : "Agree what moves first and sign off, if you choose to.";
  }
}

/** Multipart fields for detect / dry run / import / re-sync. */
export function uploadFields(entity: string | null, columnMap: Record<string, string> | null): Record<string, string> {
  const out: Record<string, string> = {};
  if (entity) out.entity = entity;
  if (columnMap) out.column_map = JSON.stringify(columnMap);
  return out;
}
