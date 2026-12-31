import type { Device, IngestResult } from "./types";

const base = {
  vendor: "Rockwell Automation",
  parent: "Local" as string | null,
  address: null as string | null,
  keying: "CompatibleModule" as string | null,
  inhibited: false,
  is_controller: false,
};

const d = (o: Partial<Device> & Pick<Device, "name" | "catalog_number" | "raw_catalog_number">): Device => ({
  series: null,
  firmware: null,
  slot: null,
  ...base,
  ...o,
});

/** The filler's controller in the one demo story (lib/mock/story): data/rehearsal/plc/L2_Filler.L5X, parsed. */
export const MOCK_RESULT: IngestResult = {
  source_type: "l5x",
  controller: { name: "L2_Filler", processor_type: "1756-L61", firmware: "20.011" },
  devices: [
    d({ name: "Local", catalog_number: "1756-L61", raw_catalog_number: "1756-L61", firmware: "20.011", parent: "Local", slot: 0, keying: "ExactMatch", is_controller: true }),
    d({ name: "ENET_1", catalog_number: "1756-ENBT", series: "A", raw_catalog_number: "1756-ENBT/A", firmware: "6.001", slot: 1, address: "192.168.1.11" }),
    d({ name: "DI_Slot2", catalog_number: "1756-IB16", series: "A", raw_catalog_number: "1756-IB16/A", firmware: "3.001", slot: 2 }),
    d({ name: "DO_Slot3", catalog_number: "1756-OB16E", series: "A", raw_catalog_number: "1756-OB16E/A", firmware: "3.002", slot: 3, keying: "Disabled", inhibited: true }),
    d({ name: "Filler_VFD", catalog_number: "20G1ANC022JN0NNNNN", raw_catalog_number: "20G1ANC022JN0NNNNN", firmware: "11.001", parent: "ENET_1", address: "192.168.1.50" }),
  ],
  warnings: [],
};

// ---- v2 mocks (offline mode) ----
import type { CopilotAnswer, Match, NameplateProposal, StoreroomImportResult, StoreroomItem } from "./types";

const item = (o: Partial<StoreroomItem> & Pick<StoreroomItem, "catalog_number" | "raw_catalog_number">): StoreroomItem => ({
  series: null, description: null, manufacturer: "Rockwell Automation", qty_on_hand: 0,
  bin_location: null, min_qty: null, unit_cost: null, ...o,
});

/** The PLC parts in the story's storeroom (data/rehearsal/spares/lakeside_storeroom_2027-01-04.csv): the 1756-ENBT
 *  has none on the shelf (use case 2); the 1756-OB16E on the shelf is series B, the rack's is series A. */
export const MOCK_ITEMS: StoreroomItem[] = [
  item({ catalog_number: "1756-IB16", series: "A", raw_catalog_number: "1756-IB16/A", description: "16pt DC input", qty_on_hand: 1, bin_location: "MR-A-02", min_qty: 1, unit_cost: "450.00" }),
  item({ catalog_number: "1756-OB16E", series: "B", raw_catalog_number: "1756-OB16E/B", description: "16pt DC output", qty_on_hand: 1, bin_location: "MR-A-03", min_qty: 1, unit_cost: "520.00" }),
  item({ catalog_number: "1756-ENBT", series: "A", raw_catalog_number: "1756-ENBT/A", description: "EtherNet/IP bridge", qty_on_hand: 0, bin_location: "MR-A-04", min_qty: 1, unit_cost: "1250.50" }),
];

export const MOCK_IMPORT: StoreroomImportResult = { items: MOCK_ITEMS, rejected: [], readings: [] };

/** Offline stand-in for POST /match. Display-only; the real verdict comes from the API's deterministic matcher. */
export function mockMatch(devices: Device[], items: StoreroomItem[]): Match[] {
  return devices.map((dev) => {
    const same = items.filter((i) => i.catalog_number === dev.catalog_number && i.qty_on_hand > 0);
    const exact = same.filter((i) => i.series === dev.series);
    const wrong = same.filter((i) => i.series !== dev.series);
    const bins = (xs: StoreroomItem[]) => xs.map((i) => i.bin_location).filter((b): b is string => !!b);
    const sum = (xs: StoreroomItem[]) => xs.reduce((n, i) => n + i.qty_on_hand, 0);
    const m = {
      device_name: dev.name, catalog_number: dev.catalog_number, series: dev.series,
      qty_available: 0, bins: [] as string[], mismatch_series: [] as string[], mismatch_qty: 0, mismatch_bins: [] as string[],
    };
    if (exact.length) return { ...m, match_type: "exact" as const, qty_available: sum(exact), bins: bins(exact) };
    if (wrong.length) {
      return { ...m, match_type: "series_mismatch" as const, mismatch_series: wrong.map((i) => i.series ?? "—"), mismatch_qty: sum(wrong), mismatch_bins: bins(wrong) };
    }
    return { ...m, match_type: "no_spare" as const };
  });
}

export const MOCK_NAMEPLATE: NameplateProposal = {
  manufacturer: "Rockwell Automation", catalog_number: "1756-IB16/A", catalog_number_normalized: "1756-IB16", series: "A",
  product_type: "Digital input module", serial_number: "C0A1B2C3", firmware: null, voltage: "10-31V DC", current: null,
  frequency: null, date_code: "2019-08",
  confidence: { manufacturer: 0.98, catalog_number: 0.95, series: 0.8, product_type: 0.7, serial_number: 0.55, voltage: 0.88, date_code: 0.45 },
  overall_confidence: 0.76, unreadable_fields: ["firmware", "current", "frequency"], notes: ["Mock proposal: no AI provider contacted."],
};

export function mockCopilot(question: string, devices: Device[]): CopilotAnswer {
  const cited = devices.filter((x) => question.toLowerCase().includes(x.name.toLowerCase())).map((x) => x.name);
  const citations = cited.length ? cited : devices.slice(0, 2).map((x) => x.name);
  return {
    text: `Mock answer (no AI provider contacted). I looked at ${citations.join(", ")}. Verify against the cited device records before acting.`,
    citations, tool_calls_made: ["mock"],
  };
}
