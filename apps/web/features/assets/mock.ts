/**
 * Mock mode (no API configured): a browser-only stand-in for the asset endpoints so the screens can be
 * tried and screenshotted. Detection and mapping mirror parser.assets loosely; the real parsing,
 * fixed-rule mapping and AI suggestions happen on the server.
 */
import { readCsv } from "@/features/work-orders/mock";
import { PREVIEW_LIMIT } from "./logic";
import { SAMPLE_CSV } from "./sample";
import type {
  AcceptResult, AssetFormat, AssetImport, AssetMachine, AssetPreview, AssetProposal, ImportOptions, PlannedRow, RejectedRow,
} from "./types";

const key = (h: string) => h.toLowerCase().replace(/[^a-z0-9]/g, "");

const PROFILES: { name: Exclude<AssetFormat, "generic">; signature: string[][]; columns: Record<string, string[]> }[] = [
  { name: "maximo", signature: [["assetnum"]], columns: {
    external_id: ["assetnum"], description: ["description"], manufacturer: ["manufacturer"], model: ["modelnum", "model"],
    serial: ["serialnum"], location: ["location"], parent: ["parent"], criticality: ["priority"], install_year: ["installdate"],
    category: ["assettype"] } },
  { name: "sap_pm", signature: [["equipment"], ["manufacturer", "modelnumber", "functionalloc", "objecttype"]], columns: {
    external_id: ["equipment"], description: ["descriptionoftechnicalobject", "description"], manufacturer: ["manufacturer"],
    model: ["modelnumber"], serial: ["manufserialno"], location: ["functionalloc", "functionallocation"],
    parent: ["superordequip"], criticality: ["abcindicator"], install_year: ["constructyear"], category: ["objecttype"] } },
  { name: "fiix", signature: [["code"], ["make"], ["name"]], columns: {
    external_id: ["code"], description: ["name"], manufacturer: ["make"], model: ["model"], serial: ["serialnumber"],
    location: ["location"], parent: ["parentasset"], criticality: ["priority"], install_year: ["yearinstalled"],
    category: ["assetcategory"] } },
];

export const MOCK_FIELDS = ["external_id", "description", "manufacturer", "model", "serial", "location", "parent",
  "criticality", "install_year", "category"];

const VENDORS: Record<string, string> = {
  "atlas copco": "Atlas Copco", fanuc: "FANUC", mitutoyo: "Mitutoyo", keyence: "Keyence", trane: "Trane",
  grundfos: "Grundfos", schuler: "Schuler", siemens: "Siemens", "allen-bradley": "Rockwell Automation",
  "rockwell automation": "Rockwell Automation", demag: "Demag", kaeser: "Kaeser Kompressoren",
};
const RULES: [string, RegExp][] = [
  ["servo_press", /\bpress\b/], ["robot_cell", /robot/], ["compressor", /compressor/], ["pump", /\bpump\b/],
  ["hvac_chiller", /chiller/], ["test_measurement", /gauge|caliper/], ["vision_system", /vision|camera/],
  ["conveyor", /conveyor/], ["material_handling", /crane|hoist/],
];
const SUGGEST: Record<string, string[]> = {
  external_id: ["assetid", "id", "tag", "code"], description: ["description", "name", "what"],
  manufacturer: ["manufacturer", "make", "brand"], model: ["model", "type"], serial: ["serial", "serialnumber"],
  location: ["location", "area", "line"], parent: ["parent", "partof"], criticality: ["criticality", "crit", "priority"],
  install_year: ["year", "installdate"], category: ["category", "assettype"],
};

function detect(headers: string[]): Exclude<AssetFormat, "generic"> | null {
  const keys = new Set(headers.map(key));
  if (keys.has("wonum") || keys.has("order")) return null;
  return PROFILES.find((p) => p.signature.every((g) => g.some((k) => keys.has(k))))?.name ?? null;
}

function resolve(fmt: AssetFormat, headers: string[], override: Record<string, string>): Record<string, string> {
  const byKey = new Map(headers.map((h) => [key(h), h]));
  const out: Record<string, string> = {};
  const p = PROFILES.find((x) => x.name === fmt);
  if (p) for (const [f, ks] of Object.entries(p.columns)) { const h = ks.map((k) => byKey.get(k)).find(Boolean); if (h) out[f] = h; }
  for (const [f, h] of Object.entries(override)) { if (h) out[f] = h; else delete out[f]; }
  return out;
}

function suggest(headers: string[]): Record<string, string> {
  const byKey = new Map(headers.map((h) => [key(h), h]));
  const out: Record<string, string> = {};
  for (const [f, ks] of Object.entries(SUGGEST)) {
    const h = ks.map((k) => byKey.get(k)).find((x) => x && !Object.values(out).includes(x));
    if (h) out[f] = h;
  }
  return out;
}

function criticality(t: string): number | null | "bad" {
  if (!t) return null;
  const w = { A: 5, B: 3, C: 1, HIGH: 5, MEDIUM: 3, LOW: 1 }[t.toUpperCase()];
  if (w) return w;
  const n = Number(t);
  return Number.isInteger(n) && n >= 1 && n <= 5 ? n : "bad";
}

interface Parsed { preview: AssetPreview; planned: PlannedRow[] }

function parse(text: string, o: ImportOptions): Parsed {
  const all = readCsv(text).filter((r) => r.some((c) => c.trim()));
  const headers = (all[0] ?? []).map((h) => h.trim());
  const data = all.slice(1);
  const rows = data.slice(0, PREVIEW_LIMIT).map((r, i) => ({ row_number: i + 2,
    ...Object.fromEntries(headers.map((h, j) => [h, r[j] ?? ""])) }));
  const detected = detect(headers);
  const fmt: AssetFormat = o.format === "auto" ? (detected ?? "generic") : o.format;
  const formats = (["maximo", "sap_pm", "fiix", "generic"] as const).map((name) => ({ name, label: name }));
  const base = { detected_format: detected, headers, fields: MOCK_FIELDS, required_fields: ["external_id"], rows, formats };
  const cols = resolve(fmt, headers, o.columnMap);
  if ((fmt === "generic" && !Object.keys(o.columnMap).length) || !cols.external_id) {
    const preview: AssetPreview = { ...base, format: fmt, needs_mapping: true,
      column_map: Object.keys(o.columnMap).length ? o.columnMap : suggest(headers), total_rows: 0, valid_rows: 0,
      rejected: [], clean_rows: 0, needs_review_rows: 0, lines: [], categories: {}, planned: [] };
    return { preview, planned: [] };
  }
  const at = (r: string[], f: string) => { const i = cols[f] ? headers.indexOf(cols[f]) : -1; return i >= 0 ? (r[i] ?? "").trim() : ""; };
  const rejected: RejectedRow[] = [];
  const planned: PlannedRow[] = [];
  const seen = new Map<string, number>();
  const loc = new Map<string, string>();
  data.forEach((r, i) => {
    const row = i + 2;
    const id = at(r, "external_id");
    const crit = criticality(at(r, "criticality"));
    if (!id) { rejected.push({ row, reason: "missing asset id" }); return; }
    if (seen.has(id)) { rejected.push({ row, reason: `duplicate asset id '${id}' (first seen on row ${seen.get(id)})` }); return; }
    if (crit === "bad") { rejected.push({ row, reason: `criticality '${at(r, "criticality")}' is not 1-5, A/B/C or high/medium/low; map another column or leave it out` }); return; }
    seen.set(id, row);
    if (at(r, "location")) loc.set(id, at(r, "location"));
    const desc = at(r, "description");
    const mfr = VENDORS[at(r, "manufacturer").toLowerCase()] ?? null;
    const model = at(r, "model") || null;
    const text = `${at(r, "category")} ${desc}`.toLowerCase();
    const rule = RULES.find(([, rx]) => rx.test(text));
    const reasons = [
      ...(mfr ? [] : [at(r, "manufacturer") ? `manufacturer '${at(r, "manufacturer")}' is not a known vendor name` : "manufacturer missing"]),
      ...(model ? [] : ["model missing"]), ...(rule ? [] : ["category not resolved by a rule"]),
    ];
    planned.push({ row, external_id: id, name: desc || id, line: at(r, "location") || at(r, "parent") || null,
      manufacturer: mfr, model, category: rule?.[0] ?? "other",
      category_reason: rule ? `description matches the ${rule[0]} rule` : "no category rule matches",
      clean: reasons.length === 0, review_reasons: reasons });
  });
  for (const p of planned) if (p.line && !loc.has(p.external_id)) p.line = loc.get(p.line) ?? null;
  const categories: Record<string, number> = {};
  for (const p of planned) categories[p.category] = (categories[p.category] ?? 0) + 1;
  const preview: AssetPreview = { ...base, format: fmt, needs_mapping: false, column_map: cols, total_rows: data.length,
    valid_rows: planned.length, rejected, clean_rows: planned.filter((p) => p.clean).length,
    needs_review_rows: planned.filter((p) => !p.clean).length,
    lines: [...new Set(planned.map((p) => p.line ?? "Unassigned assets"))].sort(), categories,
    planned: planned.slice(0, PREVIEW_LIMIT) };
  return { preview, planned };
}

/** XLSX cannot be read in the browser mock: it stands in with the sample register. */
export function mockPreview(text: string | null, o: ImportOptions): AssetPreview {
  return parse(text ?? SAMPLE_CSV, o).preview;
}

let lastImport: { imp: AssetImport; planned: PlannedRow[] } | null = null;
const accepted = new Set<string>();

export function mockImport(filename: string, text: string | null, o: ImportOptions): AssetImport {
  const { preview, planned } = parse(text ?? SAMPLE_CSV, o);
  const messy = planned.filter((p) => !p.clean);
  const imp: AssetImport = {
    id: "imp-mock-1", filename, format: preview.format, plant_id: o.plantId || "plant-asset-register",
    total_rows: preview.total_rows, imported_rows: preview.valid_rows, rejected_rows: preview.rejected.length,
    machines_created: preview.valid_rows, machines_updated: 0, lines_created: preview.lines.length,
    clean_rows: preview.clean_rows, needs_review_rows: messy.length, proposals: o.normalize ? messy.length : 0,
    ai_status: messy.length === 0 ? "not_needed" : o.normalize ? "done" : "skipped",
    rejected: preview.rejected, created_at: new Date().toISOString(),
  };
  lastImport = { imp, planned };
  accepted.clear();
  return imp;
}

const GUESS: Record<string, [string | null, string | null, string, number]> = {
  "ATLAS GA37 COMP #2": ["Atlas Copco", "GA37", "compressor", 0.86],
  "KEYENCE IV3 SENSOR STN4": ["Keyence", "IV3", "vision_system", 0.62],
};

function machineOf(p: PlannedRow): AssetMachine {
  return { id: `m-${p.external_id}`, name: p.name, line_id: `l-${p.line ?? "unassigned"}`, line_name: p.line ?? "Unassigned assets",
    external_id: p.external_id, source_format: "maximo", source_row: p.row, manufacturer: p.manufacturer, model: p.model,
    serial_number: null, category: p.category, criticality: null, install_year: null, location: p.line,
    parent_machine_id: null, import_id: lastImport?.imp.id ?? null };
}

export function mockProposals(): AssetProposal[] {
  if (!lastImport || lastImport.imp.proposals === 0) return [];
  return lastImport.planned.filter((p) => !p.clean && !accepted.has(`x-${p.external_id}`)).map((p) => {
    const [manufacturer, model, category, confidence] = GUESS[p.name] ?? [null, null, "other", 0.3];
    const text = `description: ${p.name}`;
    return { id: `x-${p.external_id}`, source_kind: "asset_register", target_table: "machine", status: "proposed", confidence,
      model: "mock", payload: { manufacturer, model, category, notes: null, warnings: confidence < 0.5 ? ["model missing in the source text"] : [],
        machine_id: `m-${p.external_id}`, external_id: p.external_id, import_id: lastImport!.imp.id },
      evidence: [{ id: `e-${p.external_id}`, kind: "text_span", locator: { file: lastImport!.imp.filename, row: p.row }, excerpt: text }] };
  });
}

export function mockUnmatched(): AssetMachine[] {
  if (!lastImport) return [];
  return lastImport.planned.filter((p) => !p.clean && !accepted.has(`x-${p.external_id}`)).map(machineOf);
}

export function mockAccept(id: string, fix: { manufacturer?: string; model?: string; category?: string }): AcceptResult {
  const prop = mockProposals().find((p) => p.id === id) ?? mockProposals()[0];
  const plan = lastImport!.planned.find((p) => `x-${p.external_id}` === prop.id)!;
  accepted.add(prop.id);
  const machine = { ...machineOf(plan), manufacturer: fix.manufacturer ?? prop.payload.manufacturer ?? null,
    model: fix.model ?? prop.payload.model ?? null, category: fix.category ?? prop.payload.category ?? "other" };
  return { machine, proposal: { ...prop, status: "confirmed", target_id: machine.id } };
}
