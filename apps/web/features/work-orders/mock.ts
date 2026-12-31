/**
 * Mock mode (no API configured): a browser-only stand-in for the work-order endpoints so the screens
 * can be tried and screenshotted. Detection mirrors parser.workorders.formats loosely; the real
 * parsing, validation and matching happen on the server.
 */
import { dateNote, decideDates } from "../try/stop-log";
import { FORMAT_LABELS, PREVIEW_LIMIT } from "./logic";
import type { ImportOptions, WorkOrder, WorkOrderFormat, WorkOrderImport, WorkOrderPreview } from "./types";

const key = (h: string) => h.toLowerCase().replace(/[^a-z0-9]/g, "");

const PROFILES: { name: Exclude<WorkOrderFormat, "generic">; signature: string[][]; columns: Record<string, string[]> }[] = [
  { name: "maximo", signature: [["wonum"]], columns: {
    external_id: ["wonum"], opened_at: ["reportdate", "actstart"], closed_at: ["actfinish"], asset_ref: ["assetnum", "location"],
    part_ref: ["itemnum"], description: ["description"], failure_code: ["failurecode", "problemcode"], downtime_hours: ["downtime"], type: ["worktype"] } },
  { name: "sap_pm", signature: [["order"], ["ordertype"], ["equipment", "functionalloc", "functionallocation"]], columns: {
    external_id: ["order"], opened_at: ["createdon"], closed_at: ["actualfinish"], asset_ref: ["equipment", "functionalloc"],
    part_ref: ["material"], description: ["description"], failure_code: ["damagecode", "damage"], downtime_hours: ["breakdowndur", "breakdownduration"], type: ["ordertype"] } },
  { name: "fiix", signature: [["workordercode", "maintenancetype"], ["asset", "assets"], ["datecreated"]], columns: {
    external_id: ["workordercode", "code"], opened_at: ["datecreated"], closed_at: ["datecompleted"], asset_ref: ["asset", "assets"],
    part_ref: ["partnumber"], description: ["summaryofissue", "description"], failure_code: ["problemcode"], downtime_hours: ["downtimehours"], type: ["maintenancetype"] } },
];

export const MOCK_FIELDS = ["external_id", "opened_at", "closed_at", "asset_ref", "part_ref", "description", "failure_code",
  "downtime_minutes", "downtime_hours", "type"];

/** Minimal RFC 4180 reader (quotes, doubled quotes, CRLF); delimiter sniffed from the header line. */
export function readCsv(text: string): string[][] {
  const src = text.replace(/^﻿/, "");
  const first = src.split(/\r?\n/, 1)[0] ?? "";
  const delim = [",", ";", "\t", "|"].sort((a, b) => first.split(b).length - first.split(a).length)[0];
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = "";
  let quoted = false;
  for (let i = 0; i < src.length; i++) {
    const ch = src[i];
    if (quoted) {
      if (ch === '"' && src[i + 1] === '"') { cell += '"'; i++; }
      else if (ch === '"') quoted = false;
      else cell += ch;
    } else if (ch === '"' && cell === "") quoted = true;
    else if (ch === delim) { row.push(cell); cell = ""; }
    else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && src[i + 1] === "\n") i++;
      row.push(cell); rows.push(row); row = []; cell = "";
    } else cell += ch;
  }
  if (cell !== "" || row.length) { row.push(cell); rows.push(row); }
  return rows;
}

export function mockPreview(text: string, o: ImportOptions): WorkOrderPreview {
  const [headerRow = [], ...body] = readCsv(text);
  const headers = headerRow.map((h) => h.trim());
  const keys = new Map(headers.map((h) => [key(h), h]));
  const detected = PROFILES.find((p) => p.signature.every((g) => g.some((k) => keys.has(k))));
  const format: WorkOrderFormat = o.format !== "auto" ? o.format : detected?.name ?? "generic";
  const profile = PROFILES.find((p) => p.name === format);
  const columnMap: Record<string, string> = {};
  for (const [field, ks] of Object.entries(profile?.columns ?? {})) {
    const h = ks.map((k) => keys.get(k)).find(Boolean);
    if (h) columnMap[field] = h;
  }
  Object.assign(columnMap, Object.fromEntries(Object.entries(o.columnMap).filter(([, h]) => h)));
  const rows: Record<string, string | number>[] = [];
  body.forEach((r, i) => {
    if (!r.some((c) => c.trim())) return;
    rows.push({ row_number: i + 2, ...Object.fromEntries(headers.map((h, j) => [h, r[j] ?? ""])) });
  });
  const needsMapping = !columnMap.external_id || !columnMap.opened_at || (!columnMap.asset_ref && !columnMap.part_ref);
  const rejected = needsMapping ? [] : rows
    .filter((r) => !String(r[columnMap.external_id] ?? "").trim() || !String(r[columnMap.opened_at] ?? "").trim())
    .map((r) => ({ row: Number(r.row_number), reason: String(r[columnMap.external_id] ?? "").trim() ? "missing open date" : "missing work order id" }));
  const opened = rows.map((r) => String(r[columnMap.opened_at] ?? ""));
  const note = needsMapping ? null : dateNote(columnMap.opened_at, decideDates(opened, o.dayFirst === undefined ? undefined : o.dayFirst ? "day_first" : "month_first"));
  return {
    readings: note ? [note] : [],
    detected_format: detected?.name ?? null, format, needs_mapping: needsMapping, headers, column_map: columnMap,
    fields: MOCK_FIELDS, required_fields: ["external_id", "opened_at"], rows: rows.slice(0, PREVIEW_LIMIT),
    total_rows: needsMapping ? 0 : rows.length, valid_rows: needsMapping ? 0 : rows.length - rejected.length, rejected,
    formats: (Object.keys(FORMAT_LABELS) as WorkOrderFormat[]).map((name) => ({ name, label: FORMAT_LABELS[name] })),
  };
}

export function mockImport(filename: string, p: WorkOrderPreview): WorkOrderImport {
  const imported = p.valid_rows;
  const asset = p.column_map.asset_ref;
  const unmatched = asset ? p.rows.filter((r) => !String(r[asset] ?? "").trim() || /unknown/i.test(String(r[asset]))).length : 0;
  return {
    id: "mock-import", filename, format: p.format, total_rows: p.total_rows, imported_rows: imported,
    rejected_rows: p.rejected.length, matched_rows: Math.max(imported - unmatched, 0), unmatched_rows: Math.min(unmatched, imported),
    rejected: p.rejected, created_at: null,
  };
}

const base = { closed_at: null, raw_part_ref: null, machine_id: null, device_id: null, match_method: null,
  source_format: "maximo" as const, match_status: "matched" as const };

/** Demo failure history for one device (synthetic). */
export function mockHistory(): WorkOrder[] {
  return [
    { ...base, id: "wo-1", external_id: "WO-1001", opened_at: "2026-09-04T08:15:00+00:00", closed_at: "2026-09-04T11:15:00+00:00",
      asset_ref: "PRESS-LINE-01", part_ref: "1756-ENBT", description: "Replaced failed Ethernet module after comms loss",
      failure_code: "COMMLOSS", downtime_minutes: 180, type: "corrective", is_failure: true, match_reason: "part matches one installed device",
      source_file: "maximo-2026.csv", source_row: 2 },
    { ...base, id: "wo-2", external_id: "WO-0877", opened_at: "2026-02-11T13:40:00+00:00",
      asset_ref: "PRESS-LINE-01", part_ref: "1756-ENBT", description: "Intermittent link drops, reseated module",
      failure_code: "COMMLOSS", downtime_minutes: 50, type: "corrective", is_failure: true, match_reason: "part matches one installed device",
      source_file: "maximo-2026.csv", source_row: 9 },
    { ...base, id: "wo-3", external_id: "WO-0702", opened_at: "2025-10-01T07:00:00+00:00",
      asset_ref: "PRESS-LINE-01", part_ref: "1756-ENBT", description: "Quarterly PM on network cabinet",
      failure_code: null, downtime_minutes: 0, type: "preventive", is_failure: false, match_reason: "asset matches a machine name",
      source_file: "maximo-2025.csv", source_row: 14 },
  ];
}

export function mockUnmatched(): WorkOrder[] {
  return [
    { ...base, id: "wo-u1", external_id: "WO-1007", opened_at: "2026-07-01T06:00:00+00:00", asset_ref: "Unknown asset",
      part_ref: "1756-IB16", description: "Input card replaced", failure_code: "IOFAIL", downtime_minutes: 90,
      type: "corrective", is_failure: true, match_status: "unmatched",
      match_reason: "no machine name close to asset 'Unknown asset' (best token score 0.33); part 1756-IB16 matches 2 devices; pick one manually",
      source_file: "maximo-2026.csv", source_row: 8 },
  ];
}
