/**
 * PartChip words, pure (unit-tested in part-chip.test.ts). The same badge everywhere a part number shows:
 *   "3 on shelf · B12"   "0 on shelf · lead time 6 wk"   "discontinued · alternate in stock"
 * Counts come from the one availability answer (features/parts, batched per page). Nothing here says a part fits:
 * an alternate is "in stock" or not; whether it can replace the part is a rule verdict on the device page.
 */
import { sparesHref } from "../../features/parts/links";
import type { PartAvailabilityItem } from "../../features/parts/types";

export type ChipState = "in_stock" | "none" | "discontinued";
export type ChipTone = "success" | "danger" | "info";

export interface Chip {
  state: ChipState;
  tone: ChipTone;
  /** The words on the badge. Color is never the only signal. */
  text: string;
}

export function leadWeeks(days: number): number {
  return days <= 0 ? 0 : Math.ceil(days / 7);
}

function where(item: PartAvailabilityItem): string | null {
  const first = item.on_shelf.find((x) => x.quantity > 0);
  if (!first) return null;
  return first.bin || first.storeroom_name || null;
}

function stock(item: PartAvailabilityItem): string {
  const w = where(item);
  return `${item.on_shelf_total} on shelf${w ? ` · ${w}` : ""}`;
}

/** The badge for one part. ``alternate``: the availability of a listed successor, when the screen knows one. */
export function chipState(item: PartAvailabilityItem, alternate?: PartAvailabilityItem | null): Chip {
  if (item.lifecycle.status === "discontinued") {
    if (item.on_shelf_total > 0) return { state: "discontinued", tone: "info", text: `discontinued · ${stock(item)}` };
    if (alternate) {
      return alternate.on_shelf_total > 0
        ? { state: "discontinued", tone: "info", text: "discontinued · alternate in stock" }
        : { state: "discontinued", tone: "danger", text: "discontinued · alternate not in stock" };
    }
    return { state: "discontinued", tone: "danger", text: "discontinued · 0 on shelf" };
  }
  if (item.on_shelf_total > 0) return { state: "in_stock", tone: "success", text: stock(item) };
  const lead = item.lead_time ? `lead time ${leadWeeks(item.lead_time.days)} wk` : "lead time unknown";
  return { state: "none", tone: "danger", text: `0 on shelf · ${lead}` };
}

/** "Reserve": the spares page for this part, where the storeroom record is. Nothing is written to a CMMS. */
export function reserveHref(catalog: string, plantId: string | null | undefined): string {
  return `${sparesHref({ plant: plantId ?? null, catalog })}&reserve=1`;
}
