/**
 * One answer per fact on a part card (brief 162). A Find a part card once showed two lead times ("lead time 2 wk",
 * "Lead time 10 days") and two statuses (a green "Active" from the datasheet next to "Unknown · No confirmed record").
 * The card now reads each fact from one place:
 * - lifecycle: a confirmed record (the plant's own, or a lifecycle record with a source) decides; a datasheet alone
 *   is shown as "Unconfirmed", with what the datasheet says on hover;
 * - lead time: the most specific one, the part's availability record, else the spec sheet; its source on hover;
 * - stock: the counts only; the lead time is said once, by the card.
 * Pure, unit-tested in part-facts.test.ts. Nothing here decides fit: that stays a rule verdict.
 */
import { LIFECYCLE_LABEL, toLifecycleStatus, type LifecycleStatus } from "../../components/ui/lifecycle";
import { chipState } from "../../components/parts/part-chip-logic";
import type { PartAvailabilityItem } from "./types";

/** What a selection match says about the part (features/selection PartResult). */
export interface MatchFacts {
  lifecycle_status: string;
  lifecycle_from: "plant record" | "datasheet";
  lead_time_days: number | null;
  /** The spec sheet. */
  source: string;
}

export interface CardLifecycle { status: LifecycleStatus; label: string; confirmed: boolean; title: string }

export function cardLifecycle(match: MatchFacts, avail: PartAvailabilityItem | null): CardLifecycle {
  const rec = avail?.lifecycle;
  if (rec?.source_url) {
    return { status: rec.status, label: rec.label, confirmed: true, title: `Confirmed lifecycle record: ${rec.source_url}` };
  }
  const status = toLifecycleStatus(match.lifecycle_status);
  if (match.lifecycle_from === "plant record") {
    return { status, label: LIFECYCLE_LABEL[status], confirmed: true, title: "Your plant's confirmed lifecycle record" };
  }
  const says = status === "unknown" ? "nothing" : LIFECYCLE_LABEL[status];
  return { status: "unknown", label: "Unconfirmed", confirmed: false, title: `Not confirmed: the datasheet says ${says}, and there is no confirmed lifecycle record yet.` };
}

export interface CardLead { days: number; text: string; source: string; title: string }

const daysText = (d: number) => (d === 0 ? "In stock at distributor" : `${d} day${d === 1 ? "" : "s"}`);

export function cardLead(match: Pick<MatchFacts, "lead_time_days" | "source">, avail: PartAvailabilityItem | null): CardLead | null {
  if (avail?.lead_time) {
    const { days, source } = avail.lead_time;
    return { days, text: daysText(days), source, title: `Lead time from the part's availability record: ${source}` };
  }
  if (match.lead_time_days == null) return null;
  const days = match.lead_time_days;
  return { days, text: daysText(days), source: match.source, title: `Lead time from the spec sheet: ${match.source}` };
}

/** The stock words without the lead time ("None in stock", or the counts as the API words them). */
export function stockOnly(item: PartAvailabilityItem): string {
  return item.on_shelf_total > 0 ? item.summary : "None in stock";
}

/**
 * True when the part's PartChip already says the lead time ("0 on shelf · lead time 2 wk", or "lead time unknown"):
 * the card then shows no second one. Every part number is a PartChip (brief 108), and the chip has no way to leave
 * the lead time out.
 */
export function chipShowsLead(item: PartAvailabilityItem | null): boolean {
  return item != null && chipState(item).state === "none";
}
