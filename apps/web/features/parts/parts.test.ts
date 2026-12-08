import { test } from "node:test";
import assert from "node:assert/strict";
import { createAvailabilityLoader } from "./batcher";
import {
  ACTION_LABELS, belowMin, catalogKey, installedSummary, normalizeCatalog, otherPlantsSummary, partActions, shelfSummary,
  uniqueCatalogs, workOrderLine,
} from "./logic";
import { cadHref, proposalsHref, readPrefill, replacementHref, selectHref, sparesHref, troubleshootHref } from "./links";
import { mockAvailability, mockItem } from "./mock";
import type { ShelfLocation } from "./types";
import { seedRecommendations, MOCK_PLANTS as SPARE_PLANTS } from "../spares/mock";
import { DEMO_FIX_PART, DEMO_PLANT } from "../demo/line";
import { mockAnswer } from "../troubleshoot/mock";
import { mockDeviceId } from "../../lib/mock-ids";
import { DEMO_PROPOSALS } from "../proposals/demo-data";
import { matchesLoss, partCatalogs } from "../proposals/logic";
import { forMachine } from "../cad/logic";


const loc = (name: string, qty: number, bin: string | null = null): ShelfLocation =>
  ({ storeroom_id: name, storeroom_name: name, plant_id: null, plant_name: null, bin, quantity: qty, min_qty: null });

test("normalizeCatalog follows parser.core.normalize_catalog_number", () => {
  assert.deepEqual(normalizeCatalog("1756-L61/B"), ["1756-L61", "B"]);
  assert.deepEqual(normalizeCatalog(" 1756-en2t / d "), ["1756-EN2T", "D"]);
  assert.deepEqual(normalizeCatalog("1756-IB16 Series A"), ["1756-IB16", "A"]);
  assert.deepEqual(normalizeCatalog("1756-IB16 SER. A"), ["1756-IB16", "A"]);
  assert.deepEqual(normalizeCatalog("FX3U-32MR/ES"), ["FX3U-32MR/ES", null]);
  assert.equal(catalogKey("1756-ib16 / a"), catalogKey("1756-IB16/A"));
});

test("summary words match the API and never hide zero", () => {
  assert.equal(shelfSummary([loc("Storeroom A", 3, "12")], null), "3 in Storeroom A (bin 12)");
  assert.equal(shelfSummary([loc("A", 3, "12"), loc("B", 1), loc("C", 1, "9")], null), "3 in A (bin 12), 1 in B, +1 more");
  assert.equal(shelfSummary([], { days: 10 }), "None in stock: 10-day lead time");
  assert.equal(shelfSummary([loc("A", 0)], null), "None in stock: lead time not known");
  assert.equal(otherPlantsSummary([{ plant_id: "p2", plant_name: "Akron plant", quantity: 2, storerooms: ["X"] }]), "2 at Akron plant");
  assert.equal(otherPlantsSummary([{ plant_id: null, plant_name: null, quantity: 1, storerooms: ["Cage"] }]), "1 in Cage (no plant)");
  assert.equal(otherPlantsSummary([]), null);
});

test("installed summary", () => {
  const m = (n: string, c: number) => ({ machine_id: n, machine_name: n, plant_id: "p", plant_name: "P", count: c, device_ids: [] });
  assert.equal(installedSummary([m("Cap press", 2), m("Filler", 1), m("Wrapper", 1)]), "Installed on Cap press (2), Filler +1 more");
  assert.equal(installedSummary([]), null);
});

test("the same four actions with the same labels everywhere", () => {
  const item = mockItem("22F-D013N104", "plant-akron");
  const a = partActions({ catalog: "22F-D013N104", plantId: "plant-akron", from: "troubleshoot", item });
  assert.deepEqual(a.map((x) => x.label), [ACTION_LABELS.alternative, ACTION_LABELS.spares, ACTION_LABELS.replacement, ACTION_LABELS.work_order]);
  assert.deepEqual(a.map((x) => x.label), ["Find alternative", "See spares", "Check replacement", "Add to work order"]);
  assert.equal(a[0].href, "/select?plant=plant-akron&catalog=22F-D013N104&from=troubleshoot");
  assert.equal(a[1].href, "/spares?plant=plant-akron&catalog=22F-D013N104");
  assert.equal(a[2].href, null);   // the cap press drive is not a device in the offline plant: no dead link
  const ib16 = partActions({ catalog: "1756-IB16/A", plantId: "plant-akron", from: "spares", item: mockItem("1756-IB16/A", "plant-akron") });
  assert.equal(ib16[2].href, `/devices/${mockDeviceId("mach-filler", "DI_Slot2")}?tab=replacement`);
  assert.equal(a[3].href, null);
  const none = partActions({ catalog: "SYN-IME18-08P", plantId: null, from: "selection", item: mockItem("SYN-IME18-08P", null) });
  assert.equal(none[2].href, null);   // not installed anywhere: no device to check against
  assert.equal(partActions({ catalog: "X", plantId: null, from: "device", item: null, deviceId: "d 1" })[2].href, "/devices/d%201?tab=replacement");
});

test("work order line is text to paste, with the same stock words", () => {
  const item = mockItem("22F-D013N104", "plant-akron");
  assert.equal(workOrderLine("22F-D013N104", item, 2),
    "2 x 22F-D013N104 · None in stock: 10-day lead time · also 1 at Toledo (new site) · Lifecycle: Active Mature");
  assert.equal(workOrderLine("X", null), "1 x X");
});

test("deep links prefill the next screen", () => {
  assert.equal(selectHref({ plant: "p 1", catalog: "1756-L61/B", from: "retrofit" }), "/select?plant=p+1&catalog=1756-L61%2FB&from=retrofit");
  assert.equal(selectHref({}), "/select");
  assert.equal(sparesHref({ catalog: "1756-IB16/A" }), "/spares?catalog=1756-IB16%2FA");
  assert.equal(troubleshootHref("mach-press", "E-415"), "/machines/mach-press/troubleshoot?code=E-415");
  assert.equal(proposalsHref("line-a1", "CAPJAM"), "/lines/line-a1/proposals?loss=CAPJAM");
  assert.equal(cadHref("mach-press"), "/cad?machine=mach-press");
  assert.equal(replacementHref("dev-1"), "/devices/dev-1?tab=replacement");
  const q = new URLSearchParams("plant=plant-akron&catalog=%2022F-D013N104%20&from=nope");
  assert.deepEqual(readPrefill((k) => q.get(k)), { plant: "plant-akron", catalog: "22F-D013N104", from: null });
});

test("unique catalogs keep order and merge spellings", () => {
  assert.deepEqual(uniqueCatalogs(["1756-IB16/A", null, "", "1756-ib16 / a", "22F-D013N104"]), ["1756-IB16/A", "22F-D013N104"]);
});

test("loader: one batch call per screen, per plant, cached", async () => {
  const seen: Array<[string[], string | null]> = [];
  const tasks: Array<() => void> = [];
  let t = 0;
  const loader = createAvailabilityLoader(async (cats, plant) => { seen.push([cats, plant]); return mockAvailability(cats, plant); },
    { schedule: (fn) => tasks.push(fn), now: () => t, ttlMs: 1000 });
  const ps = [loader.load("22F-D013N104", "plant-akron"), loader.load("1756-IB16/A", "plant-akron"),
    loader.load("1756-ib16 / a", "plant-akron"), loader.load("22F-D013N104", null)];
  tasks.splice(0).forEach((f) => f());
  const [a, b, c, d] = await Promise.all(ps);
  assert.equal(loader.calls, 2);
  assert.deepEqual(seen.map((x) => x[0].length), [2, 1]);       // duplicates merged
  assert.equal(a.on_shelf_total, 0);
  assert.equal(b.on_shelf_total, 1);
  assert.equal(c, b);
  assert.equal(d.on_shelf_total, 1);                              // every plant: Toledo's 1
  await loader.load("22F-D013N104", "plant-akron");             // cached
  assert.equal(loader.calls, 2);
  t = 5000;
  const again = loader.load("22F-D013N104", "plant-akron");
  tasks.splice(0).forEach((f) => f());
  await again;
  assert.equal(loader.calls, 3);                                  // expired
});

test("loader: an error rejects the batch and is not cached", async () => {
  const tasks: Array<() => void> = [];
  const loader = createAvailabilityLoader(async (cats, plant) => mockAvailability(cats, plant), { schedule: (fn) => tasks.push(fn) });
  const p = loader.load("MOCK-ERROR-1", null);
  tasks.splice(0).forEach((f) => f());
  await assert.rejects(p);
  const again = loader.load("MOCK-ERROR-1", null);
  tasks.splice(0).forEach((f) => f());
  await assert.rejects(again);
  assert.equal(loader.calls, 2);
});

test("mock agrees with the spares page for every Akron row", () => {
  const plant = SPARE_PLANTS.find((p) => p.id === "plant-akron")!;
  for (const row of seedRecommendations(plant).items) {
    const it = mockItem(row.catalog_number, plant.id);
    assert.equal(it.on_shelf_total, row.on_shelf, row.catalog_number);
    assert.equal(it.other_series_on_shelf, row.mismatch_on_shelf, row.catalog_number);
    assert.equal(it.lifecycle.status, row.lifecycle_status, row.catalog_number);
  }
});

test("mock agrees with the demo story and the troubleshoot panel", () => {
  const drive = mockItem(DEMO_FIX_PART.catalogNumber, DEMO_PLANT.id);
  assert.equal(drive.on_shelf_total, DEMO_FIX_PART.qtyOnShelf);
  assert.equal(drive.lifecycle.status, DEMO_FIX_PART.lifecycleStatus);
  assert.equal(drive.summary, "None in stock: 10-day lead time");
  assert.equal(drive.other_plants_summary, "1 at Toledo (new site)");
  assert.ok(drive.installed_on.some((m) => m.machine_name === "Cap press"));
  const answer = mockAnswer("mach-press", "E-101", "");
  for (const p of answer.parts) assert.equal(mockItem(p.catalog_number, DEMO_PLANT.id).on_shelf_total, p.qty_on_shelf, p.catalog_number);
});

test("mock: zero is explicit, unknown lifecycle has no source, below min is flagged", () => {
  const none = mockItem("NOPE-1", "plant-akron");
  assert.equal(none.summary, "None in stock: lead time not known");
  assert.equal(none.lifecycle.status, "unknown");
  assert.equal(none.lifecycle.source_url, null);
  assert.equal(belowMin(mockItem("1756-IB16/A", "plant-akron")), true);
  assert.equal(belowMin(mockItem("1756-EN2T/D", "plant-akron")), false);
});

test("mock: proposal evidence and part availability agree on shelf counts", () => {
  for (const p of DEMO_PROPOSALS) {
    for (const cat of partCatalogs(p)) {
      const src = p.sources.find((s) => s.id === `part:${cat}`)!;
      const said = /(\d+) on the shelf/.exec(src.detail);
      if (!said) continue;
      assert.equal(mockItem(cat, "plant-akron").on_shelf_total, Number(said[1]), `${p.title}: ${cat}`);
    }
  }
});

test("deep-link receivers: ?loss= matches a reason code or a group key; ?machine= scopes CAD parts", () => {
  assert.equal(matchesLoss("mach-press|JAM", "JAM"), true);
  assert.equal(matchesLoss("mach-press|JAM", "jam"), true);
  assert.equal(matchesLoss("mach-press|JAM", "mach-press|JAM"), true);
  assert.equal(matchesLoss("mach-press|JAM", "TRQ"), false);
  assert.equal(matchesLoss("mach-press|JAM", null), false);
  const parts = [{ id: "a", machine_id: "mach-press" }, { id: "b", machine_id: null }, { id: "c", machine_id: "mach-filler" }];
  assert.deepEqual(forMachine(parts, "mach-press").map((p) => p.id), ["a"]);
  assert.equal(forMachine(parts, null).length, 3);
});
