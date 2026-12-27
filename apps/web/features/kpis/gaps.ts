/** Stretches nothing could be read for (brief 336): wording, the empty days on the trend, and the trust label. Pure.
 *  Such a stretch is never drawn as a line and never counted as running or stopped. Times are UTC. */
import type { Trust } from "@/features/data-quality/types";
import { translator, type Locale, type Translate } from "../../lib/i18n/index";
import { TRUST_LABEL, hhmm, minutesText } from "../data-quality/logic";

export interface KpiGap { start: string; end: string; reason: string }

const DAY = 86_400_000;
const dayName = (iso: string, locale: Locale = "en") => new Date(iso).toLocaleDateString(locale === "es" ? "es-US" : "en-US", { month: "short", day: "numeric", timeZone: "UTC" });
const spanOf = (g: KpiGap) => (Date.parse(g.end) - Date.parse(g.start)) / 60_000;

export const gapMinutes = (gaps: KpiGap[]) => gaps.reduce((m, g) => m + spanOf(g), 0);
export const lengthText = (m: number, t: Translate) => (m < 1 ? t("not_read.under_minute") : minutesText(m));

export function gapLines(gaps: KpiGap[], t: Translate = translator("en"), locale: Locale = "en"): string[] {
  return gaps.map((g) => t("not_read.span", {
    from: `${dayName(g.start, locale)} ${hhmm(g.start)}`, to: `${dayName(g.end, locale)} ${hhmm(g.end)}`,
    time: lengthText(spanOf(g), t), reason: g.reason,
  }));
}

/** The trend's days in order, with an empty entry for each day that has no data because it fell in a gap. */
export function trendDays<T extends { key: string }>(days: T[], gaps: KpiGap[]): { key: string; data: T | null }[] {
  const out = new Map<string, T | null>(days.map((d) => [d.key, d]));
  const times = days.map((d) => Date.parse(`${d.key.slice(0, 10)}T00:00:00Z`));
  for (const g of gaps) {
    for (let t = Math.floor(Date.parse(g.start) / DAY) * DAY; t < Date.parse(g.end) && times.length; t += DAY) {
      const key = new Date(t).toISOString().slice(0, 10);
      if (!out.has(key)) out.set(key, null);
    }
  }
  return [...out].sort(([a], [b]) => a.localeCompare(b)).map(([key, data]) => ({ key, data }));
}

/** A KPI whose window holds a gap is not "trusted": it says to check it, and why. */
export function trustWithGaps(trust: Trust | null | undefined, gaps: KpiGap[]): Trust | null | undefined {
  if (!gaps.length || (trust && trust.status !== "trusted")) return trust;
  const total = gapMinutes(gaps);
  return {
    status: "check",
    label: TRUST_LABEL.check,
    reasons: [`${minutesText(total)} not read, so left out of these numbers`],
    gaps: gaps.map((g) => ({ start: g.start, end: g.end, minutes: spanOf(g) })),
    minutes_affected: total,
  };
}
