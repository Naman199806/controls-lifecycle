/** Pure helpers for the line setup wizard (brief 196): ordering, validation, the check list, the CSV asset list and the
 *  line map layout. No fetches, no React: unit-tested in logic.test.ts. The server checks everything again. */
import type { Basics, CheckItem, ImportRow, Klass, People, SetupMachine, SetupStation, StepKey } from "./types";

export const STEPS: { key: StepKey; label: string; hint: string }[] = [
  { key: "basics", label: "Line basics", hint: "Product, shifts, ideal rate, planned stops" },
  { key: "stations", label: "Stations", hint: "In flow order; mark the bottleneck" },
  { key: "machines", label: "Machines", hint: "Per station: vendor, model, catalog number" },
  { key: "people", label: "People", hint: "Line owner, maintenance lead, members" },
  { key: "check", label: "Check and finish", hint: "What is set and what is missing" },
];
export const stepIndex = (k: StepKey) => STEPS.findIndex((s) => s.key === k) + 1;
export const stepFromParam = (v: string | null | undefined, fallback = 1): number => {
  const n = Number(v);
  return Number.isInteger(n) && n >= 1 && n <= STEPS.length ? n : fallback;
};

export const SHIFT_PATTERNS: { value: string; label: string }[] = [
  { value: "1x8", label: "One 8-hour shift" }, { value: "2x8", label: "Two 8-hour shifts" },
  { value: "3x8", label: "Three 8-hour shifts" }, { value: "continuous", label: "Continuous (24/7)" }, { value: "custom", label: "Custom" },
];
export const CLASS_LABEL: Record<Klass, string> = { A: "A: line stops if it fails", B: "B: slows the line", C: "C: little effect" };
export const CLASS_TO_CRITICALITY: Record<Klass, number> = { A: 5, B: 3, C: 1 };
export const MAX_STATIONS = 100;

/** `ids` with `item` moved to `toIndex` (clamped). Unknown item: an unchanged copy. */
export function moveItem<T>(ids: T[], item: T, toIndex: number): T[] {
  const out = [...ids];
  const at = out.indexOf(item);
  if (at < 0) return out;
  out.splice(at, 1);
  out.splice(Math.max(0, Math.min(toIndex, out.length)), 0, item);
  return out;
}

/** Splits "a, b; c\nd" into trimmed unique items (case-insensitive), keeping the first spelling. */
export function splitList(text: string): string[] {
  const seen = new Map<string, string>();
  for (const p of text.split(/[,;\n]/)) { const t = p.trim().replace(/\s+/g, " "); if (t) seen.set(t.toLowerCase(), seen.get(t.toLowerCase()) ?? t); }
  return [...seen.values()];
}

export interface BasicsForm { name: string; products: string; shift_pattern: string; ideal_rate: string; stops: { name: string; minutes: string }[] }

/** Field -> message for the basics form; empty when it can be saved. Everything but the name is optional. */
export function basicsErrors(f: BasicsForm): Record<string, string> {
  const e: Record<string, string> = {};
  if (!f.name.trim()) e.name = "Give the line a name.";
  if (f.ideal_rate.trim()) {
    const r = Number(f.ideal_rate);
    if (!Number.isFinite(r) || r <= 0) e.ideal_rate = "Enter units per minute as a number above 0.";
  }
  f.stops.forEach((s, i) => {
    if (!s.name.trim() && !s.minutes.trim()) return;
    if (!s.name.trim()) e[`stop-${i}`] = "Name this planned stop.";
    else if (!Number.isFinite(Number(s.minutes)) || s.minutes.trim() === "" || Number(s.minutes) < 0 || Number(s.minutes) > 480) e[`stop-${i}`] = "Minutes per shift: 0 to 480.";
  });
  return e;
}

export function basicsBody(f: BasicsForm): Basics & { name: string } {
  return {
    name: f.name.trim(), products: splitList(f.products), shift_pattern: f.shift_pattern || null,
    ideal_rate_per_min: f.ideal_rate.trim() ? Number(f.ideal_rate) : null,
    planned_stops: f.stops.filter((s) => s.name.trim()).map((s) => ({ name: s.name.trim(), minutes_per_shift: Number(s.minutes) })),
  };
}

/** A new station name's problem, or null. Names are unique ignoring case. */
export function stationNameProblem(name: string, others: string[]): string | null {
  const t = name.trim();
  if (!t) return "Name the station.";
  if (t.length > 120) return "Station names are at most 120 characters.";
  if (others.some((o) => o.trim().toLowerCase() === t.toLowerCase())) return `There is already a station called ${t}.`;
  return null;
}

/** The line map and check list, from the same data the server uses. Mirrors store.line_setup.checklist. */
export function checklist(basics: Basics, people: People, stations: SetupStation[], unassigned: SetupMachine[]): CheckItem[] {
  const machines = stations.flatMap((s) => s.machines);
  const incomplete = machines.filter((m) => !(m.vendor && m.model && m.criticality_class));
  const empty = stations.filter((s) => s.machines.length === 0);
  const stops = basics.planned_stops ?? [];
  const names = (xs: { name: string }[]) => xs.slice(0, 5).map((x) => x.name).join(", ");
  const item = (key: string, label: string, done: boolean, step: StepKey, detail: string, required = false): CheckItem => ({ key, label, done, step, detail, required });
  return [
    item("products", "Product(s)", !!basics.products?.length, "basics", basics.products?.join(", ") || "Add at least one product"),
    item("shifts", "Shift pattern", !!basics.shift_pattern, "basics", basics.shift_pattern || "Choose a shift pattern"),
    item("rate", "Ideal rate", basics.ideal_rate_per_min != null, "basics", basics.ideal_rate_per_min != null ? `${basics.ideal_rate_per_min} units/min` : "Set the ideal rate in units per minute"),
    item("planned_stops", "Planned stops", stops.length > 0, "basics", stops.map((x) => `${x.name} ${x.minutes_per_shift} min`).join(", ") || "Add breaks and changeovers"),
    item("stations", "Stations in flow order", stations.length > 0, "stations", stations.length ? `${stations.length} stations` : "Add at least one station", true),
    item("bottleneck", "Bottleneck marked", stations.some((s) => s.is_bottleneck), "stations", stations.find((s) => s.is_bottleneck)?.name ?? "Mark the constraint station"),
    item("machines", "Machines on stations", machines.length > 0, "machines", machines.length ? `${machines.length} machines` : "Add at least one machine", true),
    item("empty_stations", "Every station has a machine", stations.length > 0 && empty.length === 0, "machines", stations.length && !empty.length ? "All stations have machines" : names(empty) || "Add stations first"),
    item("unassigned", "No machine left without a station", unassigned.length === 0, "machines", unassigned.length ? `${unassigned.length} not on a station: ${names(unassigned)}` : "All machines are on a station"),
    item("machine_details", "Vendor, model and criticality on every machine", machines.length > 0 && incomplete.length === 0, "machines",
      machines.length && !incomplete.length ? "Complete" : `${incomplete.length} machines need details: ${names(incomplete)}`),
    item("owner", "Line owner", !!people.owner?.name, "people", people.owner?.name || "Choose the line owner"),
    item("maintenance_lead", "Maintenance lead", !!people.maintenance_lead?.name, "people", people.maintenance_lead?.name || "Choose the maintenance lead"),
  ];
}
export const isReady = (c: CheckItem[]) => c.filter((x) => x.required).every((x) => x.done);

// ---- asset list (CSV) -----------------------------------------------------------------------------------------

const HEADERS: Record<string, keyof ImportRow> = {
  station: "station", "station name": "station", area: "station", zone: "station", cell: "station", process: "station",
  machine: "machine", "machine name": "machine", asset: "machine", "asset name": "machine", equipment: "machine", name: "machine", description: "machine",
  vendor: "vendor", manufacturer: "vendor", oem: "vendor", make: "vendor", brand: "vendor",
  model: "model", "model number": "model", type: "model",
  "catalog number": "catalog_number", "catalog no": "catalog_number", catalog: "catalog_number", "part number": "catalog_number", "part no": "catalog_number", "cat no": "catalog_number",
  serial: "serial", "serial number": "serial", "serial no": "serial", sn: "serial",
  "install year": "install_year", year: "install_year", "year installed": "install_year", installed: "install_year", "year built": "install_year",
  criticality: "criticality_class", class: "criticality_class", "criticality class": "criticality_class", abc: "criticality_class",
  bottleneck: "bottleneck", constraint: "bottleneck",
};

function splitLine(line: string, d: string): string[] {
  const out: string[] = []; let cur = ""; let q = false;
  for (let i = 0; i < line.length; i++) {
    const c = line[i];
    if (q) { if (c === '"') { if (line[i + 1] === '"') { cur += '"'; i++; } else q = false; } else cur += c; }
    else if (c === '"') q = true;
    else if (c === d) { out.push(cur); cur = ""; }
    else cur += c;
  }
  out.push(cur);
  return out.map((x) => x.trim());
}

export interface ParsedAssets { rows: ImportRow[]; problems: string[]; mapped: string[]; ignored: string[] }
export const MAX_IMPORT_ROWS = 500;

/** Reads a pasted or uploaded asset list (CSV; Excel: save as CSV). Needs a station column and a machine column. */
export function parseAssetCsv(raw: string): ParsedAssets {
  const text = raw.replace(/^﻿/, "");
  const lines = text.split(/\r?\n/).filter((l) => l.trim());
  const none: ParsedAssets = { rows: [], problems: [], mapped: [], ignored: [] };
  if (lines.length < 2) return { ...none, problems: ["Add a header row and at least one machine."] };
  const first = lines[0];
  const d = [",", ";", "\t"].map((c) => [c, first.split(c).length] as const).sort((a, b) => b[1] - a[1])[0][0];
  const heads = splitLine(first, d).map((h) => h.toLowerCase().replace(/[_\-]+/g, " ").replace(/\s+/g, " ").trim());
  const cols = heads.map((h) => HEADERS[h] ?? null);
  const ignored = heads.filter((_, i) => !cols[i]);
  const mapped = [...new Set(cols.filter(Boolean) as string[])];
  const problems: string[] = [];
  if (!cols.includes("station")) problems.push("No station column found. Name it Station (or Area, Zone, Cell).");
  if (!cols.includes("machine")) problems.push("No machine column found. Name it Machine (or Asset, Equipment).");
  if (problems.length) return { rows: [], problems, mapped, ignored };
  if (lines.length - 1 > MAX_IMPORT_ROWS) return { rows: [], problems: [`At most ${MAX_IMPORT_ROWS} machines per import: split the file.`], mapped, ignored };
  const rows: ImportRow[] = [];
  lines.slice(1).forEach((l, i) => {
    const cells = splitLine(l, d);
    const r: Record<string, string> = {};
    cols.forEach((c, j) => { if (c && cells[j]) r[c] = cells[j]; });
    if (!r.station || !r.machine) { problems.push(`Row ${i + 2}: needs a station and a machine name.`); return; }
    const row: ImportRow = { station: r.station, machine: r.machine, vendor: r.vendor ?? null, model: r.model ?? null, catalog_number: r.catalog_number ?? null, serial: r.serial ?? null };
    const bad: string[] = [];
    if (r.install_year) {
      const y = Number(r.install_year);
      if (Number.isInteger(y) && y >= 1900 && y <= 2100) row.install_year = y; else bad.push(`Row ${i + 2}: install year ${r.install_year} is not a year.`);
    }
    if (r.criticality_class) {
      const k = r.criticality_class.trim().toUpperCase().charAt(0);
      if (k === "A" || k === "B" || k === "C") row.criticality_class = k; else bad.push(`Row ${i + 2}: criticality must be A, B or C.`);
    }
    if (bad.length) { problems.push(...bad); return; }   // a row with a value we cannot read is left out, never guessed
    if (r.bottleneck && /^(y|yes|true|1|x)$/i.test(r.bottleneck.trim())) row.bottleneck = true;
    rows.push(row);
  });
  return { rows, problems, mapped, ignored };
}

export const CSV_TEMPLATE = "Station,Machine,Vendor,Model,Catalog number,Serial,Install year,Criticality,Bottleneck\n" +
  "Filler,Filler 1,Krones AG,Modulfill,,F-1001,2014,A,yes\nFiller,Filler PLC,Rockwell Automation,ControlLogix L61,1756-L61,P-2002,2014,A,\nCapper,Capper 1,Sidel Group,Capper,,C-3003,2016,B,\n";

// ---- line map -------------------------------------------------------------------------------------------------

export interface MapNode {
  id: string; name: string; x: number; y: number; w: number; h: number; bottleneck: boolean;
  buffer: number | null; machines: { id: string; name: string; x: number; y: number; w: number; h: number }[];
}
export interface MapLayout { width: number; height: number; nodes: MapNode[]; arrows: { x1: number; x2: number; y: number }[] }
const NODE_W = 150, GAP = 44, HEAD = 34, M_H = 26, M_GAP = 6, PAD = 10;

/** Left-to-right layout: one column per station in flow order, its machines stacked under the station name. */
export function mapLayout(stations: SetupStation[]): MapLayout {
  const maxM = Math.max(1, ...stations.map((s) => s.machines.length));
  const h = HEAD + PAD + maxM * (M_H + M_GAP);
  const nodes: MapNode[] = stations.map((s, i) => {
    const x = PAD + i * (NODE_W + GAP);
    return {
      id: s.id, name: s.name, x, y: PAD, w: NODE_W, h, bottleneck: s.is_bottleneck, buffer: s.buffer_after,
      machines: s.machines.map((m, j) => ({ id: m.id, name: m.name, x: x + 8, y: PAD + HEAD + j * (M_H + M_GAP), w: NODE_W - 16, h: M_H })),
    };
  });
  const arrows = nodes.slice(1).map((n, i) => ({ x1: nodes[i].x + NODE_W, x2: n.x, y: PAD + HEAD / 2 }));
  return { width: PAD * 2 + Math.max(1, stations.length) * NODE_W + Math.max(0, stations.length - 1) * GAP, height: h + PAD * 2, nodes, arrows };
}
