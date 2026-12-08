/**
 * Offline stand-in for POST /parts/availability (mock mode: no NEXT_PUBLIC_INGEST_URL). Synthetic data only.
 *
 * One stock table for the whole app, so a part shows the same numbers on Select a part, troubleshoot,
 * retrofit, CAD, proposals, manuals, the device page and spares. It agrees with the other mocks
 * (spares rows for Akron Assembly, the demo story's spindle drive, the troubleshoot parts panel, the
 * selection shelf): features/parts/mock.test.ts checks that. Counting follows the API: same base catalog
 * number, same series when both name one; another series is shown apart and never counted.
 */
import { ApiError } from "../../lib/api/client";
import { mockDeviceId } from "../../lib/mock-ids";
import { normalizeCatalog, otherPlantsSummary, shelfSummary } from "./logic";
import type { InstalledOn, OtherPlantStock, PartAvailabilityItem, PartAvailabilityResponse, PartLifecycle, ShelfLocation } from "./types";

const AKRON = { id: "plant-akron", name: "Akron Assembly" };
const TOLEDO = { id: "plant-toledo", name: "Toledo (new site)" };
const BOTTLING = { id: "plant-bottling", name: "Bottling plant" };
export const MOCK_AVAILABILITY_PLANTS = [AKRON, TOLEDO, BOTTLING];

interface StockRow { cat: string; plant: { id: string; name: string } | null; room: string; roomId: string; bin: string | null; qty: number; min?: number }
interface InstalledRow { cat: string; machineId: string; machine: string; plant: { id: string; name: string }; count: number; deviceId?: string }

const MAIN = "Akron main crib";
const STOCK: StockRow[] = [
  // Akron Assembly: agrees with the spares mock (features/spares/mock.ts seedRecommendations).
  { cat: "1756-IB16/A", plant: AKRON, room: MAIN, roomId: "store-akron", bin: "A-01-02", qty: 1, min: 2 },
  { cat: "1756-L61/A", plant: AKRON, room: MAIN, roomId: "store-akron", bin: "A-01-01", qty: 2 },
  { cat: "1756-EN2T/D", plant: AKRON, room: MAIN, roomId: "store-akron", bin: "A-02-04", qty: 1, min: 1 },
  { cat: "6ES7315-2EH14-0AB0", plant: AKRON, room: MAIN, roomId: "store-akron", bin: "S-01-01", qty: 1 },
  { cat: "1769-L33ER/A", plant: AKRON, room: MAIN, roomId: "store-akron", bin: "A-03-02", qty: 2 },
  { cat: "2711P-T10C21D8S", plant: AKRON, room: MAIN, roomId: "store-akron", bin: "H-01", qty: 2 },
  { cat: "22F-D013N104", plant: AKRON, room: MAIN, roomId: "store-akron", bin: "D-02", qty: 0, min: 1 },
  // The troubleshoot panel's motor cable for the Cap press (features/troubleshoot/mock.ts).
  { cat: "2090-CPWM7DF-16AA10", plant: AKRON, room: MAIN, roomId: "store-akron", bin: "B-12", qty: 1 },
  // Parts the demo improvement proposals cite (features/proposals/demo-data.ts "part:" evidence).
  { cat: "42KL-D1LB-F4", plant: AKRON, room: MAIN, roomId: "store-akron", bin: "E-07", qty: 2 },
  { cat: "TH-CL-38", plant: AKRON, room: MAIN, roomId: "store-akron", bin: "T-11", qty: 0 },
  // Elsewhere: what "2 at Toledo" means.
  { cat: "22F-D013N104", plant: TOLEDO, room: "Toledo stores", roomId: "store-toledo", bin: "T-4", qty: 1 },
  { cat: "1756-IB16/A", plant: TOLEDO, room: "Toledo stores", roomId: "store-toledo", bin: "T-1", qty: 2 },
  // Bottling plant: agrees with the selection mock shelf (features/selection/mock.ts SITES).
  { cat: "SYN-O5G-CLR", plant: BOTTLING, room: "Main stores", roomId: "store-bottling", bin: "S-2", qty: 2 },
  { cat: "SYN-E3Z-CLR", plant: BOTTLING, room: "Main stores", roomId: "store-bottling", bin: "S-3", qty: 6 },
];

// deviceId only where the offline plant really holds that device (the filler's PLC, lib/mock.ts MOCK_RESULT), so
// "Check replacement" never opens a device page that does not exist. Elsewhere the action is hidden.
const INSTALLED: InstalledRow[] = [
  { cat: "22F-D013N104", machineId: "mach-press", machine: "Cap press", plant: AKRON, count: 2 },
  { cat: "22F-D013N104", machineId: "mach-filler", machine: "Filler PLC cell", plant: AKRON, count: 2 },
  { cat: "22F-D013N104", machineId: "mach-wrap", machine: "Case wrapper", plant: AKRON, count: 1 },
  { cat: "22F-D013N104", machineId: "mach-cnc", machine: "CNC mill 1", plant: AKRON, count: 1 },
  { cat: "1756-IB16/A", machineId: "mach-filler", machine: "Filler PLC cell", plant: AKRON, count: 12, deviceId: mockDeviceId("mach-filler", "DI_Slot2") },
  { cat: "1756-L61/B", machineId: "mach-filler", machine: "Filler PLC cell", plant: AKRON, count: 1, deviceId: mockDeviceId("mach-filler", "Local") },
  { cat: "1756-EN2T/D", machineId: "mach-filler", machine: "Filler PLC cell", plant: AKRON, count: 3 },
  { cat: "2090-CPWM7DF-16AA10", machineId: "mach-press", machine: "Cap press", plant: AKRON, count: 1 },
  { cat: "SYN-WLG16-C69", machineId: "mach-filler-2", machine: "Filler 2", plant: BOTTLING, count: 1 },
  { cat: "SYN-PZ-CLRW", machineId: "mach-capper-1", machine: "Capper 1", plant: BOTTLING, count: 1 },
];

const SRC = "https://vendor.example/lifecycle-notices";
const LIFECYCLE: Record<string, Pick<PartLifecycle, "status" | "source_url"> & { last_time_buy?: string }> = {
  "1756-IB16": { status: "end_of_life", source_url: `${SRC}/1756-IB16`, last_time_buy: "2027-06-30" },
  "1756-L61": { status: "discontinued", source_url: `${SRC}/1756-L61` },
  "22F-D013N104": { status: "active_mature", source_url: `${SRC}/22F` },
  "1756-EN2T": { status: "active", source_url: `${SRC}/1756-EN2T` },
  "42KL-D1LB-F4": { status: "active", source_url: `${SRC}/42KL` },
  "TH-CL-38": { status: "active", source_url: `${SRC}/TH-CL-38` },
  "6ES7315-2EH14-0AB0": { status: "end_of_life", source_url: "https://vendor.example/siemens/6ES7315" },
  "1734-IB8": { status: "active", source_url: `${SRC}/1734-IB8` },
  "1769-L33ER": { status: "active", source_url: `${SRC}/1769-L33ER` },
  "2711P-T10C21D8S": { status: "active_mature", source_url: `${SRC}/2711P` },
  "2090-CPWM7DF-16AA10": { status: "active", source_url: `${SRC}/2090-CPWM7DF` },
  "SYN-PZ-CLRW": { status: "discontinued", source_url: "https://vendor.example/notices/SYN-PZ-CLRW" },
};

/** Datasheet lead times (synthetic). Selection parts match features/selection/mock.ts. */
const DS = "https://datasheets.example";
const LEAD: Record<string, { days: number; source: string }> = {
  "22F-D013N104": { days: 10, source: `${DS}/rockwell/22F-D013N104.pdf` },
  "1734-IB8": { days: 21, source: `${DS}/rockwell/1734-IB8.pdf` },
  "SYN-WLG16-C69": { days: 10, source: `${DS}/sick/SYN-WLG16-C69.pdf` },
  "SYN-PZ-CLRW": { days: 3, source: `${DS}/keyence/SYN-PZ-CLRW.pdf` },
  "SYN-O5G-CLR": { days: 21, source: `${DS}/ifm/SYN-O5G-CLR.pdf` },
  "SYN-QS18-CLR69": { days: 35, source: `${DS}/banner/SYN-QS18-CLR69.pdf` },
  "SYN-GLV18-CLR": { days: 7, source: `${DS}/pepperl-fuchs/SYN-GLV18-CLR.pdf` },
  "SYN-E3Z-CLR": { days: 5, source: `${DS}/omron/SYN-E3Z-CLR.pdf` },
  "SYN-IME18-08P": { days: 3, source: `${DS}/sick/SYN-IME18-08P.pdf` },
  "SYN-IGS-M18-SS": { days: 5, source: `${DS}/ifm/SYN-IGS-M18-SS.pdf` },
};

const LABEL: Record<PartLifecycle["status"], string> = {
  active: "Active", active_mature: "Active Mature", end_of_life: "End of Life", discontinued: "Discontinued", unknown: "Unknown",
};

const seriesOk = (want: string | null, have: string | null) => !want || !have || want === have;

/** One part as the API would answer it for `plantId` (every plant when null). */
export function mockItem(catalog: string, plantId: string | null): PartAvailabilityItem {
  const [base, series] = normalizeCatalog(catalog);
  const rows = STOCK.filter((r) => normalizeCatalog(r.cat)[0] === base);
  const same = rows.filter((r) => seriesOk(series, normalizeCatalog(r.cat)[1]));
  const other = rows.filter((r) => !seriesOk(series, normalizeCatalog(r.cat)[1]));
  const here = same.filter((r) => plantId == null || r.plant?.id === plantId);
  const locations: ShelfLocation[] = here.map((r) => ({
    storeroom_id: r.roomId, storeroom_name: r.room, plant_id: r.plant?.id ?? null, plant_name: r.plant?.name ?? null,
    bin: r.bin, quantity: Math.max(0, r.qty), min_qty: r.min ?? null,
  })).sort((a, b) => b.quantity - a.quantity || a.storeroom_name.localeCompare(b.storeroom_name));
  const others = new Map<string | null, OtherPlantStock>();
  for (const r of same) {
    if (plantId == null || r.plant?.id === plantId || r.qty <= 0) continue;
    const key = r.plant?.id ?? null;
    const o = others.get(key) ?? { plant_id: key, plant_name: r.plant?.name ?? null, quantity: 0, storerooms: [] };
    o.quantity += r.qty;
    if (!o.storerooms.includes(r.room)) o.storerooms.push(r.room);
    others.set(key, o);
  }
  const otherList = [...others.values()].sort((a, b) => b.quantity - a.quantity);
  const installed: InstalledOn[] = INSTALLED.filter((d) => {
    const [b, s] = normalizeCatalog(d.cat);
    return b === base && seriesOk(series, s);
  }).map((d) => ({ machine_id: d.machineId, machine_name: d.machine, plant_id: d.plant.id, plant_name: d.plant.name, count: d.count,
    device_ids: d.deviceId ? [d.deviceId] : [] }))
    .sort((a, b) => Number(plantId ? a.plant_id !== plantId : false) - Number(plantId ? b.plant_id !== plantId : false) || b.count - a.count);
  const lc = LIFECYCLE[base];
  const lead = LEAD[base] ?? null;
  const mins = locations.map((l) => l.min_qty).filter((m): m is number => m != null);
  return {
    catalog_number: catalog.trim(), base_catalog_number: base, series,
    on_shelf: locations.filter((l) => l.quantity > 0), on_shelf_total: locations.reduce((n, l) => n + l.quantity, 0),
    other_plants: otherList,
    other_series_on_shelf: other.filter((r) => plantId == null || r.plant?.id === plantId).reduce((n, r) => n + Math.max(0, r.qty), 0),
    installed_on: installed, installed_total: installed.reduce((n, m) => n + m.count, 0),
    lifecycle: lc
      ? { status: lc.status, label: LABEL[lc.status], source_url: lc.source_url, checked_on: "2026-12-01", last_time_buy: lc.last_time_buy ?? null, manufacturer: null }
      : { status: "unknown", label: "Unknown", source_url: null, checked_on: null, last_time_buy: null, manufacturer: null },
    spare_policy: mins.length ? { min_qty: mins.reduce((a, b) => a + b, 0), max_qty: null, source: "Storeroom min qty (storeroom import)" } : null,
    lead_time: lead,
    summary: shelfSummary(locations, lead),
    other_plants_summary: otherPlantsSummary(otherList),
  };
}

export function mockAvailability(catalogNumbers: string[], plantId: string | null): PartAvailabilityResponse {
  if (catalogNumbers.some((c) => /^MOCK-ERROR/i.test(c))) {
    throw new ApiError("STORE_INVALID_INPUT", "Availability could not be read", 500, "req-mock-availability");
  }
  const plant = MOCK_AVAILABILITY_PLANTS.find((p) => p.id === plantId) ?? null;
  return {
    plant_id: plant?.id ?? null, plant_name: plant?.name ?? null,
    items: catalogNumbers.map((c) => mockItem(c, plant ? plant.id : null)),
    note: "On the shelf counts the same catalog number (and series, when both name one). Stock in another series is shown apart and never counted. A rule verdict decides any replacement.",
  };
}
