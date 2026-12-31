/** Parts made while not read (brief 383): what a page says beside a number of parts. Pure; times are UTC. */
import type { Translate } from "../../lib/i18n/locale";
import { hhmm } from "../data-quality/logic";

export interface PartsStretch { start: string; end: string; good: number; reject: number; at_least: boolean }
export interface PartsNotRead { good: number; reject: number; at_least: boolean; stretches: PartsStretch[]; across: PartsStretch[] }

/** The counted good parts with those not read that belong to the same time. */
export const withNotRead = (counted: number, value?: PartsNotRead | null) => counted + (value?.good ?? 0);

/** The short line under a number in a table, or in a card's cell; "" when none of it was not read. */
export function cellText(value: PartsNotRead | null | undefined, t: Translate): string {
  if (!value || !(value.good || value.at_least)) return "";
  return t(value.at_least ? "partsread.cell_least" : "partsread.cell", { n: value.good.toLocaleString("en-US") });
}

export function timesText(stretches: PartsStretch[], t: Translate): string {
  return stretches.slice(-3).map((s) => t("partsread.span", { from: hhmm(s.start), to: hhmm(s.end) })).join(", ");
}

const count = (n: number) => n.toLocaleString("en-US");

/** The sentences to show, in order; empty when there is nothing to say. `counted` / `rejects` are the parts that were
 *  read (the fields that keep their meaning). */
export function notReadLines(value: PartsNotRead | null | undefined, counted: number, rejects: number, t: Translate): string[] {
  if (!value) return [];
  const out: string[] = [];
  const least = value.at_least ? "_least" : "";
  if (value.stretches.length) {
    const times = timesText(value.stretches, t);
    if (value.good || value.at_least) out.push(t(`partsread.total${least}`, { total: count(counted + value.good), n: count(value.good), times }));
    if (value.reject) out.push(t(`partsread.rejects${least}`, { total: count(rejects + value.reject), n: count(value.reject) }));
  }
  const more = value.across.reduce((n, s) => n + s.good, 0);
  const moreLeast = value.across.some((s) => s.at_least);
  if (more || moreLeast) out.push(t(`partsread.across${moreLeast ? "_least" : ""}`, { n: count(more), times: timesText(value.across, t) }));
  if (value.at_least || moreLeast) out.push(t("partsread.reset"));
  return out;
}
