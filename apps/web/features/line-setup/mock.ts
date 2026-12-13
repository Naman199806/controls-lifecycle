/**
 * Offline mock of the line setup (brief 196), used when no API is configured. Pure operations over a plain state
 * object (tested in mock.test.ts); api.ts keeps the state in sessionStorage so leaving and resuming works.
 * Mirrors services/api routes/line_setup.py: renaming or reordering keeps ids, a station with machines cannot be
 * removed, a copy leaves the template alone.
 */
import { checklist, isReady } from "./logic";
import type { Basics, ImportRow, MachineDraft, People, Setup, SetupMachine, SetupStation, StationDraft } from "./types";

export interface MockLine {
  line_id: string; plant_id: string; line_name: string; basics: Basics; people: People; step: number; sample: boolean;
  finished_at: string | null; stations: Omit<SetupStation, "machines">[]; machines: SetupMachine[];
}
export interface MockState { lines: Record<string, MockLine>; seq: number }
export const emptyState = (): MockState => ({ lines: {}, seq: 0 });

export class MockError extends Error {}
const bad = (m: string): never => { throw new MockError(m); };
const id = (s: MockState, p: string) => `${p}-s${++s.seq}`;
const get = (s: MockState, lineId: string): MockLine => s.lines[lineId] ?? bad("Line not found");

export const SAMPLE_BASICS: Basics = {
  products: ["500 ml still water", "1 l still water"], shift_pattern: "2x8", ideal_rate_per_min: 600,
  planned_stops: [{ name: "Breaks", minutes_per_shift: 30 }, { name: "Changeover", minutes_per_shift: 20 }],
};
export const SAMPLE_ROWS: ImportRow[] = [
  { station: "Depalletizer", machine: "Depalletizer 1", vendor: "Krones AG", model: "Modulpal", serial: "SAMPLE-0001", install_year: 2016, criticality_class: "C" },
  { station: "Filler", machine: "Filler 1", vendor: "Krones AG", model: "Modulfill", serial: "SAMPLE-0002", install_year: 2014, criticality_class: "A", bottleneck: true },
  { station: "Filler", machine: "Filler PLC", vendor: "Rockwell Automation", model: "ControlLogix L61", catalog_number: "1756-L61", serial: "SAMPLE-0003", install_year: 2014, criticality_class: "A" },
  { station: "Capper", machine: "Capper 1", vendor: "Sidel Group", model: "Capper", serial: "SAMPLE-0004", install_year: 2014, criticality_class: "B" },
  { station: "Labeler", machine: "Labeler 1", vendor: "Krones AG", model: "Contiroll", serial: "SAMPLE-0005", install_year: 2018, criticality_class: "B" },
  { station: "Case packer", machine: "Case packer 1", vendor: "Sidel Group", model: "Cermex", serial: "SAMPLE-0006", install_year: 2018, criticality_class: "B" },
  { station: "Palletizer", machine: "Palletizer 1", vendor: "Krones AG", model: "Modulpal", serial: "SAMPLE-0007", install_year: 2018, criticality_class: "C" },
];

const SHORT: Record<string, string> = { rockwell: "Rockwell Automation", "allen-bradley": "Rockwell Automation", siemens: "Siemens", mitsubishi: "Mitsubishi Electric" };
export const fullVendor = (v?: string | null) => { const t = (v ?? "").trim().replace(/\s+/g, " "); return t ? (SHORT[t.toLowerCase()] ?? t) : null; };
export const cleanCatalog = (v?: string | null) => { const t = (v ?? "").trim().toUpperCase().replace(/\s+/g, " "); return t || null; };

export function toSetup(l: MockLine): Setup {
  const sorted = [...l.stations].sort((a, b) => a.position - b.position);
  const stations: SetupStation[] = sorted.map((st) => ({ ...st, machines: l.machines.filter((m) => m.station_id === st.id).sort((a, b) => a.position - b.position) }));
  const unassigned = l.machines.filter((m) => !m.station_id || !l.stations.some((x) => x.id === m.station_id));
  const items = checklist(l.basics, l.people, stations, unassigned);
  return { line_id: l.line_id, line_name: l.line_name, plant_id: l.plant_id, basics: l.basics, people: l.people, step: l.step, sample: l.sample,
    finished_at: l.finished_at, stations, unassigned, checklist: items, ready: isReady(items) };
}

export function startLine(s: MockState, lineId: string, plantId: string, name: string): MockLine {
  const l: MockLine = { line_id: lineId, plant_id: plantId, line_name: name.trim() || bad("A name is required."), basics: {}, people: {}, step: 1, sample: false, finished_at: null, stations: [], machines: [] };
  s.lines[lineId] = l;
  return l;
}

/** A line known to the app (made before the wizard) opens with nothing set. */
export function ensureLine(s: MockState, lineId: string, plantId: string, name: string): MockLine {
  return s.lines[lineId] ?? startLine(s, lineId, plantId, name);
}

const bump = (l: MockLine, step?: number | null) => { if (step) l.step = Math.max(l.step, Math.min(5, step)); };

export function saveBasics(s: MockState, lineId: string, b: Basics & { name?: string }, step?: number | null): Setup {
  const l = get(s, lineId);
  const { name, ...rest } = b;
  if (name !== undefined) l.line_name = name.trim() || bad("A name is required.");
  if (rest.ideal_rate_per_min != null && !(rest.ideal_rate_per_min > 0)) bad("Ideal rate must be above 0.");
  l.basics = { ...l.basics, ...rest };
  bump(l, step);
  return toSetup(l);
}

export function savePeople(s: MockState, lineId: string, p: People, step?: number | null): Setup {
  const l = get(s, lineId);
  l.people = { ...l.people, ...p };
  bump(l, step);
  return toSetup(l);
}

export function saveStations(s: MockState, lineId: string, drafts: StationDraft[], step?: number | null): Setup {
  const l = get(s, lineId);
  const names = new Set<string>();
  for (const d of drafts) {
    const n = d.name.trim() || bad("Name the station.");
    if (names.has(n.toLowerCase())) bad(`Two stations are called ${n}.`);
    names.add(n.toLowerCase());
    if (d.id && !l.stations.some((x) => x.id === d.id)) bad("Station not found");
  }
  if (drafts.filter((d) => d.is_bottleneck).length > 1) bad("A line has one bottleneck (constraint) station.");
  const keep = new Set(drafts.map((d) => d.id).filter(Boolean));
  for (const st of l.stations) {
    if (!keep.has(st.id) && l.machines.some((m) => m.station_id === st.id)) bad("A station with machines cannot be removed: move its machines first.");
  }
  l.stations = drafts.map((d, i) => ({ id: d.id ?? id(s, "station"), name: d.name.trim(), position: i, is_bottleneck: !!d.is_bottleneck, buffer_after: d.buffer_after ?? null }));
  bump(l, step);
  return toSetup(l);
}

function checkMachine(d: { install_year?: number | null; criticality_class?: string | null }) {
  if (d.install_year != null && !(d.install_year >= 1900 && d.install_year <= 2100)) bad("Install year must be between 1900 and 2100.");
  if (d.criticality_class != null && !["A", "B", "C"].includes(d.criticality_class)) bad("Criticality must be A, B or C.");
}

export function addMachine(s: MockState, lineId: string, d: MachineDraft, machineId: string): SetupMachine {
  const l = get(s, lineId);
  if (!l.stations.some((x) => x.id === d.station_id)) bad("Station not found");
  checkMachine(d);
  const m: SetupMachine = {
    id: machineId, name: d.name.trim() || bad("Name the machine."), station_id: d.station_id,
    position: l.machines.filter((x) => x.station_id === d.station_id).length, vendor: fullVendor(d.vendor), model: d.model?.trim() || null,
    category: d.category || "other", catalog_number: cleanCatalog(d.catalog_number), serial: d.serial?.trim() || null,
    install_year: d.install_year ?? null, criticality_class: d.criticality_class ?? null,
  };
  l.machines.push(m);
  return m;
}

export function updateMachine(s: MockState, machineId: string, patch: Partial<MachineDraft>): SetupMachine {
  const l = Object.values(s.lines).find((x) => x.machines.some((m) => m.id === machineId)) ?? bad("Machine not found");
  const m = l.machines.find((x) => x.id === machineId)!;
  checkMachine(patch);
  if (patch.station_id !== undefined && patch.station_id !== m.station_id) {
    if (!l.stations.some((x) => x.id === patch.station_id)) bad("Station not found");
    m.station_id = patch.station_id;
    m.position = l.machines.filter((x) => x.station_id === patch.station_id).length;
  }
  if (patch.name !== undefined) m.name = patch.name.trim() || bad("Name the machine.");
  if (patch.vendor !== undefined) m.vendor = fullVendor(patch.vendor);
  if (patch.model !== undefined) m.model = patch.model?.trim() || null;
  if (patch.catalog_number !== undefined) m.catalog_number = cleanCatalog(patch.catalog_number);
  if (patch.serial !== undefined) m.serial = patch.serial?.trim() || null;
  if (patch.install_year !== undefined) m.install_year = patch.install_year ?? null;
  if (patch.criticality_class !== undefined) m.criticality_class = patch.criticality_class ?? null;
  return m;
}

export function finish(s: MockState, lineId: string): Setup {
  const l = get(s, lineId);
  const out = toSetup(l);
  if (!out.ready) bad("Setup is not ready to finish: " + out.checklist.filter((c) => c.required && !c.done).map((c) => c.label).join(", "));
  l.finished_at ??= new Date().toISOString();
  l.step = 5;
  return toSetup(l);
}

/** Adds stations (by name, in order of first appearance) and machines from asset-list rows. */
export function importRows(s: MockState, lineId: string, rows: ImportRow[], newMachineId: () => string, sample = false): { added: number; setup: Setup } {
  const l = get(s, lineId);
  if (rows.length > 500) bad("At most 500 machines per import.");
  for (const r of rows) {
    const key = r.station.trim().toLowerCase();
    let st = l.stations.find((x) => x.name.toLowerCase() === key);
    if (!st) { st = { id: id(s, "station"), name: r.station.trim(), position: l.stations.length, is_bottleneck: false, buffer_after: null }; l.stations.push(st); }
    addMachine(s, lineId, { ...r, name: r.machine, station_id: st.id, vendor: r.vendor, model: r.model }, newMachineId());
    if (r.bottleneck) l.stations.forEach((x) => { x.is_bottleneck = x.id === st!.id; });
  }
  if (sample) { l.sample = true; l.basics = { ...l.basics, ...SAMPLE_BASICS }; }
  bump(l, 3);
  return { added: rows.length, setup: toSetup(l) };
}

/** Template copy: basics, stations, machines (not serials, install years, people). The source is not changed. */
export function copyLine(s: MockState, sourceId: string, lineId: string, plantId: string, name: string, newMachineId: () => string): Setup {
  const src = toSetup(get(s, sourceId));
  const l = startLine(s, lineId, plantId, name);
  l.basics = JSON.parse(JSON.stringify(src.basics));
  l.step = 3;
  for (const st of src.stations) {
    const nid = id(s, "station");
    l.stations.push({ id: nid, name: st.name, position: st.position, is_bottleneck: st.is_bottleneck, buffer_after: st.buffer_after });
    for (const m of st.machines) {
      addMachine(s, lineId, { name: m.name, station_id: nid, vendor: m.vendor, model: m.model, category: m.category, catalog_number: m.catalog_number, criticality_class: m.criticality_class },
        newMachineId());
    }
  }
  return toSetup(l);
}

export const unfinished = (s: MockState, plantId?: string) =>
  Object.values(s.lines).filter((l) => !l.finished_at && (!plantId || l.plant_id === plantId)).map((l) => ({ line_id: l.line_id, name: l.line_name, step: l.step }));
