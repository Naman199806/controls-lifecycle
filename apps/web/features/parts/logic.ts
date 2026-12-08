/**
 * Part availability, pure helpers. The words match the API (services/api/src/api/routes/availability.py):
 * "3 in Storeroom A (bin 12)", "None in stock: 10-day lead time", "2 at Akron plant". Zero stock is always
 * said, never hidden. Nothing here says a part fits: a rule verdict decides any replacement.
 */
import { replacementHref, selectHref, sparesHref } from "./links";
import type { InstalledOn, OtherPlantStock, PartAvailabilityItem, PartContext, ShelfLocation } from "./types";

/** Same rule as parser.core.normalize_catalog_number: "1756-ib16 / a" -> ["1756-IB16", "A"]. */
export function normalizeCatalog(raw: string): [string, string | null] {
  const text = raw.trim().toUpperCase().split(/\s+/).join(" ");
  const slash = /^(.*?)\s*\/\s*([A-Z])$/.exec(text);
  if (slash && slash[1]) return [slash[1].replace(/ /g, ""), slash[2]];
  const word = /^(.*?)\s+SER(?:IES)?\.?\s*([A-Z])$/.exec(text);
  if (word && word[1]) return [word[1].replace(/ /g, ""), word[2]];
  return [text.replace(/ /g, ""), null];
}

/** Cache / lookup key: base plus series ("1756-IB16/A"), or the base alone. */
export function catalogKey(raw: string): string {
  const [base, series] = normalizeCatalog(raw);
  return series ? `${base}/${series}` : base;
}

export function shelfSummary(locations: ShelfLocation[], lead: { days: number } | null): string {
  const stocked = locations.filter((x) => x.quantity > 0);
  if (!stocked.length) return lead ? `None in stock: ${lead.days}-day lead time` : "None in stock: lead time not known";
  const parts = stocked.slice(0, 2).map((x) => `${x.quantity} in ${x.storeroom_name}${x.bin ? ` (bin ${x.bin})` : ""}`);
  if (stocked.length > 2) parts.push(`+${stocked.length - 2} more`);
  return parts.join(", ");
}

export function otherPlantsSummary(others: OtherPlantStock[]): string | null {
  if (!others.length) return null;
  return others.map((o) => (o.plant_id != null ? `${o.quantity} at ${o.plant_name}` : `${o.quantity} in ${o.storerooms.join(", ")} (no plant)`)).join(", ");
}

/** "Installed on Cap press (2), Filler PLC cell +2 more" or null when not installed anywhere. */
export function installedSummary(installed: InstalledOn[], max = 2): string | null {
  if (!installed.length) return null;
  const shown = installed.slice(0, max).map((m) => (m.count > 1 ? `${m.machine_name} (${m.count})` : m.machine_name));
  const rest = installed.length - max;
  return `Installed on ${shown.join(", ")}${rest > 0 ? ` +${rest} more` : ""}`;
}

export type StockTone = "success" | "danger" | "neutral";
/** In stock: success. None in stock: danger (said in words too). */
export function stockTone(item: PartAvailabilityItem): StockTone {
  return item.on_shelf_total > 0 ? "success" : "danger";
}

/** Below the storeroom minimum: worth flagging next to the count. */
export function belowMin(item: PartAvailabilityItem): boolean {
  const min = item.spare_policy?.min_qty;
  return min != null && item.on_shelf_total < min;
}

export interface PartAction { key: "alternative" | "spares" | "replacement" | "work_order"; label: string; href: string | null }

/** The same four actions, with the same labels, on every screen that shows a part. */
export const ACTION_LABELS = {
  alternative: "Find alternative",
  spares: "See spares",
  replacement: "Check replacement",
  work_order: "Add to work order",
} as const;

export function partActions(o: { catalog: string; plantId: string | null; from: PartContext; item: PartAvailabilityItem | null; deviceId?: string | null }): PartAction[] {
  const device = o.deviceId ?? o.item?.installed_on.find((m) => m.device_ids.length)?.device_ids[0] ?? null;
  return [
    { key: "alternative", label: ACTION_LABELS.alternative, href: selectHref({ plant: o.plantId, catalog: o.catalog, from: o.from }) },
    { key: "spares", label: ACTION_LABELS.spares, href: sparesHref({ plant: o.plantId, catalog: o.catalog }) },
    { key: "replacement", label: ACTION_LABELS.replacement, href: device ? replacementHref(device) : null },
    { key: "work_order", label: ACTION_LABELS.work_order, href: null },
  ];
}

/**
 * The line "Add to work order" copies, for pasting into the CMMS work order. Nothing is written to the CMMS.
 * "1 x 22F-D013N104 · None in stock: 10-day lead time · Lifecycle: Active Mature"
 */
export function workOrderLine(catalog: string, item: PartAvailabilityItem | null, qty = 1): string {
  const bits = [`${qty} x ${catalog}`];
  if (item) {
    bits.push(item.summary);
    if (item.other_plants_summary) bits.push(`also ${item.other_plants_summary}`);
    bits.push(`Lifecycle: ${item.lifecycle.label}`);
  }
  return bits.join(" · ");
}

/** Unique catalog numbers in display order (blanks dropped, same part spelled twice kept once). */
export function uniqueCatalogs(values: Array<string | null | undefined>): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const v of values) {
    if (!v || !v.trim()) continue;
    const k = catalogKey(v);
    if (!seen.has(k)) { seen.add(k); out.push(v.trim()); }
  }
  return out;
}
