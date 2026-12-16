/**
 * Offline stand-in for the spares-per-line API (mock mode: no NEXT_PUBLIC_INGEST_URL). Synthetic data only.
 * It uses the same rules as the API (./book-logic) and keeps its state in this browser (localStorage).
 */
import { ApiError } from "../../lib/api/client";
import {
  available, display, isLow, isYes, lineCoverage, partKey, readTable, reorderQty, reserveCheck, splitCatalog,
  type LinePartIn, type StockLevelIn,
} from "./book-logic";
import type {
  BookLine, BookMachine, Coverage, ImportResult, MachinePart, Movement, PartIn, Reservation, StockIn, StockRow, WhereUsed,
} from "./book-types";

const KEY = "cl.spares-book.v1";
const SRC_EOL = "https://vendor.example/lifecycle/1756-L61";
const SRC_DISC = "https://vendor.example/lifecycle/PN-OLD";

export const MOCK_BOOK_LINES: BookLine[] = [
  { id: "line-cap", name: "Capping line", plant_id: "plant-akron" },
  { id: "line-fill", name: "Filling line", plant_id: "plant-akron" },
];
export const MOCK_BOOK_MACHINES: BookMachine[] = [
  { id: "m-capper", name: "Capper 1", line_id: "line-cap", criticality: 5 },
  { id: "m-labeler", name: "Labeler 1", line_id: "line-cap", criticality: 2 },
  { id: "m-filler", name: "Filler 1", line_id: "line-fill", criticality: 4 },
];
const LIFECYCLE: Record<string, { status: string; src: string }> = {
  "1756-L61|B": { status: "end_of_life", src: SRC_EOL },
  "PN-OLD|": { status: "discontinued", src: SRC_DISC },
};

interface State { parts: MachinePart[]; stock: StockRow[]; reservations: Reservation[]; moves: Record<string, Movement[]>; n: number }
type Seed = Omit<StockRow, "id" | "plant_id" | "reserved" | "available" | "low" | "reorder_qty" | "updated_at" | "base_catalog_number" | "series" | "catalog_number"> & { cat: string };

const NOW = () => new Date().toISOString();

function stockRow(id: string, plant: string, s: Seed): StockRow {
  const { base, series } = splitCatalog(s.cat);
  const row: StockRow = { ...s, id, plant_id: plant, catalog_number: display(base, series), base_catalog_number: base, series, reserved: 0,
    available: 0, low: false, reorder_qty: 0, updated_at: NOW() };
  return recalc(row);
}
function recalc(r: StockRow): StockRow {
  return { ...r, available: available(r.on_hand, r.reserved), low: isLow(r.on_hand, r.reserved, r.min_qty),
    reorder_qty: reorderQty(r.on_hand, r.reserved, r.min_qty, r.max_qty) };
}
function mkPart(id: string, machine: string, cat: string, vendor: string, qty: number, critical: boolean, desc: string | null = null): MachinePart {
  const { base, series } = splitCatalog(cat);
  return { id, machine_id: machine, vendor, catalog_number: cat, base_catalog_number: base, series, description: desc, qty_installed: qty, critical, source: "manual" };
}

function seed(): State {
  const rows: Seed[] = [
    { cat: "1756-L61/B", vendor: "Rockwell Automation", description: "ControlLogix controller", on_hand: 1, min_qty: 1, max_qty: 2, bin: "A-01", unit_cost: "4200.00", lead_time_days: 120 },
    { cat: "BRG-6204", vendor: "SKF", description: "Deep groove bearing", on_hand: 2, min_qty: 4, max_qty: 10, bin: "B-12", unit_cost: "14.50", lead_time_days: 5 },
    { cat: "SEN-42", vendor: "Pepperl+Fuchs", description: "Inductive sensor", on_hand: 6, min_qty: 2, max_qty: 6, bin: "C-03", unit_cost: "38.00", lead_time_days: 14 },
    { cat: "1756-IB16/A", vendor: "Rockwell Automation", description: "16-point input card", on_hand: 0, min_qty: 1, max_qty: 2, bin: "A-02", unit_cost: "610.00", lead_time_days: 60 },
  ];
  return {
    parts: [
      mkPart("p1", "m-capper", "1756-L61/B", "Rockwell Automation", 1, true, "ControlLogix controller"),
      mkPart("p2", "m-capper", "PN-OLD", "Rockwell Automation", 2, true, "Legacy drive card"),
      mkPart("p3", "m-capper", "BRG-6204", "SKF", 4, true, "Deep groove bearing"),
      mkPart("p4", "m-capper", "1756-IB16/A", "Rockwell Automation", 1, false, "16-point input card"),
      mkPart("p5", "m-labeler", "SEN-42", "Pepperl+Fuchs", 3, true, "Inductive sensor"),
      mkPart("p6", "m-labeler", "BRG-6204", "SKF", 2, false),
      mkPart("p7", "m-filler", "SEN-42", "Pepperl+Fuchs", 6, true),
      // Brief 222: the same sample storeroom for the machines the demo tickets are on.
      mkPart("p8", "mach-press", "BRG-6204", "SKF", 4, true, "Deep groove bearing"),
      mkPart("p9", "mach-press", "1756-IB16/A", "Rockwell Automation", 1, false, "16-point input card"),
      mkPart("p10", "mach-filler", "1756-L61/B", "Rockwell Automation", 1, true, "ControlLogix controller"),
      mkPart("p11", "mach-robot", "SEN-42", "Pepperl+Fuchs", 2, false, "Inductive sensor"),
    ],
    stock: rows.map((r, i) => stockRow(`s${i + 1}`, "plant-akron", r)),
    reservations: [], moves: {}, n: 100,
  };
}

let mem: State | null = null;
function load(): State {
  if (mem) return mem;
  try {
    const raw = typeof window !== "undefined" ? window.localStorage.getItem(KEY) : null;
    if (raw) { mem = JSON.parse(raw) as State; return mem; }
  } catch { /* private mode: state lives until reload */ }
  mem = seed();
  return mem;
}
function save() {
  try { window.localStorage.setItem(KEY, JSON.stringify(mem)); } catch { /* ignore */ }
}
export function resetBookMock() { mem = null; try { window.localStorage.removeItem(KEY); } catch { /* ignore */ } }

const fail = (code: string, message: string, status = 422): never => { throw new ApiError(code, message, status, "mock"); };
const id = (p: string) => `${p}${load().n++}`;
const refresh = (st: State) => {
  const held = new Map<string, number>();
  for (const r of st.reservations) if (r.status === "reserved") held.set(r.stock_id, (held.get(r.stock_id) ?? 0) + r.qty);
  st.stock = st.stock.map((s) => recalc({ ...s, reserved: held.get(s.id) ?? 0 }));
};
const move = (st: State, sid: string, m: Omit<Movement, "created_at">) => { (st.moves[sid] ??= []).unshift({ ...m, created_at: NOW() }); };

function checkQty(name: string, v: unknown, lo = 0, none = false): number | null {
  if (v === null || v === undefined || v === "") { if (none) return null; return fail("STORE_INVALID_INPUT", `${name} is required`); }
  const n = Number(v);
  if (!Number.isInteger(n) || n < lo) return fail("STORE_INVALID_INPUT", `${name} must be a whole number of at least ${lo}`);
  return n;
}

export const bookMock = {
  lines: (plantId: string) => MOCK_BOOK_LINES.filter((l) => l.plant_id === plantId),
  machines: (lineId: string) => MOCK_BOOK_MACHINES.filter((m) => m.line_id === lineId),

  parts(machineId: string): MachinePart[] {
    return load().parts.filter((p) => p.machine_id === machineId).sort((a, b) => Number(b.critical) - Number(a.critical) || a.catalog_number.localeCompare(b.catalog_number));
  },
  addPart(machineId: string, b: PartIn, source: MachinePart["source"] = b.source ?? "manual"): MachinePart {
    const st = load();
    if (!b.catalog_number.trim()) fail("STORE_INVALID_INPUT", "catalog number is required");
    const qty = checkQty("qty_installed", b.qty_installed ?? 1, 1) as number;
    const { base, series } = splitCatalog(b.catalog_number);
    const hit = st.parts.find((p) => p.machine_id === machineId && p.base_catalog_number === base && p.series === series);
    if (hit) { hit.qty_installed += qty; hit.critical = hit.critical || !!b.critical; save(); return hit; }
    const p: MachinePart = { id: id("p"), machine_id: machineId, vendor: b.vendor ?? "", catalog_number: b.catalog_number.trim(), base_catalog_number: base,
      series, description: b.description ?? null, qty_installed: qty, critical: !!b.critical, source };
    st.parts.push(p); save();
    return p;
  },
  updatePart(partId: string, patch: { qty_installed?: number; critical?: boolean }): MachinePart {
    const p = load().parts.find((x) => x.id === partId) ?? fail("STORE_NOT_FOUND", "part not found", 404);
    if (patch.qty_installed !== undefined) p.qty_installed = checkQty("qty_installed", patch.qty_installed, 1) as number;
    if (patch.critical !== undefined) p.critical = patch.critical;
    save(); return p;
  },
  removePart(partId: string) { const st = load(); st.parts = st.parts.filter((p) => p.id !== partId); save(); },
  importParts(machineId: string, text: string): ImportResult {
    let rows; try { rows = readTable(text, ["catalog_number", "vendor", "description", "qty_installed", "critical"]); } catch (e) { return fail("HTTP_422", (e as Error).message); }
    const out: ImportResult = { written: 0, rejected: [] };
    for (const r of rows) {
      try {
        this.addPart(machineId, { catalog_number: String(r.catalog_number ?? ""), vendor: String(r.vendor ?? ""), description: r.description ? String(r.description) : null,
          qty_installed: r.qty_installed === null ? 1 : Number(r.qty_installed), critical: isYes(r.critical) }, "csv");
        out.written++;
      } catch (e) { out.rejected.push({ row: Number(r.row), reason: (e as Error).message }); }
    }
    return out;
  },
  whereUsed(catalog: string): WhereUsed[] {
    const { base, series } = splitCatalog(catalog);
    const out: WhereUsed[] = [];
    for (const p of load().parts) {
      if (p.base_catalog_number !== base || (series && p.series !== series)) continue;
      const m = MOCK_BOOK_MACHINES.find((x) => x.id === p.machine_id); const l = MOCK_BOOK_LINES.find((x) => x.id === m?.line_id);
      if (m && l) out.push({ machine_id: m.id, machine_name: m.name, line_id: l.id, line_name: l.name, qty_installed: p.qty_installed, critical: p.critical });
    }
    return out.sort((a, b) => a.line_name.localeCompare(b.line_name) || a.machine_name.localeCompare(b.machine_name));
  },

  stock(plantId: string): StockRow[] {
    const st = load(); refresh(st);
    return st.stock.filter((s) => s.plant_id === plantId).sort((a, b) => a.catalog_number.localeCompare(b.catalog_number));
  },
  setStock(plantId: string, b: StockIn, kind = "count"): StockRow {
    const st = load();
    if (!b.catalog_number.trim()) fail("STORE_INVALID_INPUT", "catalog number is required");
    const { base, series } = splitCatalog(b.catalog_number);
    const oh = checkQty("on_hand", b.on_hand, 0, true), mn = checkQty("min_qty", b.min_qty, 0, true), mx = checkQty("max_qty", b.max_qty, 0, true);
    let row = st.stock.find((s) => s.plant_id === plantId && s.base_catalog_number === base && s.series === series);
    const finalMin = mn ?? row?.min_qty ?? 0;
    const finalMax = mx !== null || b.clear_max ? mx : row?.max_qty ?? null;
    if (finalMax !== null && finalMax < finalMin) fail("STORE_INVALID_INPUT", "max cannot be below min");
    if (!row) {
      row = stockRow(id("s"), plantId, { cat: b.catalog_number, vendor: b.vendor ?? "", description: b.description ?? null, on_hand: oh ?? 0, min_qty: finalMin,
        max_qty: finalMax, bin: b.bin ?? null, unit_cost: b.unit_cost == null ? null : String(b.unit_cost), lead_time_days: b.lead_time_days ?? null });
      st.stock.push(row); move(st, row.id, { kind, delta: oh ?? 0, on_hand_after: oh ?? 0, work_order_ref: null, note: null });
    } else {
      const before = row.on_hand;
      Object.assign(row, { on_hand: oh ?? row.on_hand, min_qty: finalMin, max_qty: finalMax, bin: b.bin ?? row.bin,
        unit_cost: b.unit_cost == null ? row.unit_cost : String(b.unit_cost), lead_time_days: b.lead_time_days ?? row.lead_time_days,
        vendor: b.vendor ?? row.vendor, description: b.description ?? row.description, updated_at: NOW() });
      if (oh !== null && oh !== before) move(st, row.id, { kind, delta: oh - before, on_hand_after: oh, work_order_ref: null, note: null });
    }
    refresh(st); save();
    return st.stock.find((s) => s.id === row!.id)!;
  },
  importStock(plantId: string, text: string): ImportResult {
    let rows; try { rows = readTable(text, ["catalog_number", "vendor", "description", "on_hand", "min_qty", "max_qty", "bin", "unit_cost", "lead_time_days"]); } catch (e) { return fail("HTTP_422", (e as Error).message); }
    const out: ImportResult = { written: 0, rejected: [] };
    for (const r of rows) {
      try {
        this.setStock(plantId, { catalog_number: String(r.catalog_number ?? ""), on_hand: r.on_hand as never, min_qty: r.min_qty as never, max_qty: r.max_qty as never,
          bin: r.bin as string | null, unit_cost: r.unit_cost as string | null, lead_time_days: r.lead_time_days as never, vendor: r.vendor as string | null,
          description: r.description as string | null }, "import");
        out.written++;
      } catch (e) { out.rejected.push({ row: Number(r.row), reason: (e as Error).message }); }
    }
    return out;
  },
  movements(stockId: string): Movement[] { return load().moves[stockId] ?? []; },

  coverage(lineId: string): Coverage {
    const st = load(); refresh(st);
    const line = MOCK_BOOK_LINES.find((l) => l.id === lineId) ?? fail("STORE_NOT_FOUND", "line not found", 404);
    const machines = MOCK_BOOK_MACHINES.filter((m) => m.line_id === lineId);
    const parts: LinePartIn[] = st.parts.filter((p) => p.critical && machines.some((m) => m.id === p.machine_id)).map((p) => {
      const m = machines.find((x) => x.id === p.machine_id)!;
      const lc = LIFECYCLE[partKey(p.base_catalog_number, p.series)] ?? LIFECYCLE[partKey(p.base_catalog_number, null)];
      return { key: partKey(p.base_catalog_number, p.series), catalog_number: p.catalog_number, vendor: p.vendor, machine_name: m.name,
        qty_installed: p.qty_installed, criticality: m.criticality, lifecycle_status: lc?.status ?? "unknown", lifecycle_source_url: lc?.src ?? null };
    });
    const levels = new Map<string, StockLevelIn>(st.stock.filter((s) => s.plant_id === line.plant_id)
      .map((s) => [partKey(s.base_catalog_number, s.series), { on_hand: s.on_hand, reserved: s.reserved, min_qty: s.min_qty, lead_time_days: s.lead_time_days }]));
    return { line_id: line.id, line_name: line.name, ...lineCoverage(parts, levels),
      note: "Covered means at least one available in the plant storeroom (or the minimum, if higher). Exact part and series." };
  },

  reserve(stockId: string, ref: string, qty: number): Reservation {
    const st = load(); refresh(st);
    const s = st.stock.find((x) => x.id === stockId) ?? fail("STORE_NOT_FOUND", "stock row not found", 404);
    if (!ref.trim()) fail("STORE_INVALID_INPUT", "work order reference is required");
    const why = reserveCheck(s.on_hand, s.reserved, qty);
    if (why) fail("STORE_INVALID_INPUT", why.replace(/^Only/, "only").replace(/\.$/, ""));
    const r: Reservation = { id: id("r"), stock_id: s.id, plant_id: s.plant_id, catalog_number: s.catalog_number, series: s.series, bin: s.bin,
      work_order_ref: ref.trim(), qty, status: "reserved", created_at: NOW(), closed_at: null };
    st.reservations.unshift(r); move(st, s.id, { kind: "reserve", delta: 0, on_hand_after: s.on_hand, work_order_ref: r.work_order_ref, note: `reserved ${qty}` });
    refresh(st); save(); return r;
  },
  release(reservationId: string): Reservation {
    const st = load();
    const r = st.reservations.find((x) => x.id === reservationId) ?? fail("STORE_NOT_FOUND", "reservation not found", 404);
    if (r.status !== "reserved") fail("STORE_INVALID_INPUT", `reservation is already ${r.status}`);
    r.status = "released"; r.closed_at = NOW();
    const s = st.stock.find((x) => x.id === r.stock_id)!;
    move(st, s.id, { kind: "release", delta: 0, on_hand_after: s.on_hand, work_order_ref: r.work_order_ref, note: `released ${r.qty}` });
    refresh(st); save(); return r;
  },
  closeOrder(ref: string): Reservation[] {
    const st = load(); const done: Reservation[] = [];
    for (const r of [...st.reservations].reverse()) {
      if (r.work_order_ref !== ref.trim() || r.status !== "reserved") continue;
      const s = st.stock.find((x) => x.id === r.stock_id)!;
      s.on_hand = Math.max(0, s.on_hand - r.qty); s.updated_at = NOW();
      r.status = "consumed"; r.closed_at = NOW();
      move(st, s.id, { kind: "consume", delta: -r.qty, on_hand_after: s.on_hand, work_order_ref: r.work_order_ref, note: `used ${r.qty}` });
      done.push(r);
    }
    refresh(st); save(); return done;
  },
  orderReservations: (ref: string) => load().reservations.filter((r) => r.work_order_ref === ref.trim()),
  plantReservations: (plantId: string, openOnly: boolean) => load().reservations.filter((r) => r.plant_id === plantId && (!openOnly || r.status === "reserved")),
};
