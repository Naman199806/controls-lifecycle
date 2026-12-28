/** Pure helpers for "our number next to theirs" (brief 369): formatting and the page's sentences. */
import type { Translate } from "../../lib/i18n/locale";
import type { LiveCheck, LiveShift, LiveStopPair, MetricName } from "./live-types";

export const METRICS: MetricName[] = ["good", "rejects", "downtime_minutes", "stops", "availability", "oee"];
const PERCENT = new Set<string>(["availability", "oee"]);

export function figure(t: Translate, metric: string, x: number | null | undefined): string {
  if (x == null) return "—";
  const n = String(Math.round(x * 10) / 10);
  if (PERCENT.has(metric)) return `${n}%`;
  return metric === "downtime_minutes" ? t("kpilive.min", { n }) : n;
}

/** A difference or a part of one, with its sign and unit. */
export function signed(t: Translate, metric: string, x: number | null | undefined): string {
  if (x == null) return "—";
  const r = Math.round(x * 10) / 10;
  const n = `${r > 0 ? "+" : ""}${r}`;
  if (PERCENT.has(metric)) return t("kpilive.points", { n });
  return metric === "downtime_minutes" ? t("kpilive.min", { n }) : n;
}

/** The API's source text ("export: …", "typed by …", "live connection …") in the reader's language. */
export function sourceText(t: Translate, source: string | null | undefined): string {
  if (!source) return "";
  if (source.startsWith("export: stop log")) return t("kpilive.src_log") + source.slice("export: stop log".length);
  if (source.startsWith("export: ")) return t("kpilive.src_export", { where: source.slice("export: ".length) });
  if (source.startsWith("typed by ")) return t("kpilive.src_typed", { who: source.slice("typed by ".length) });
  if (source.startsWith("live connection")) return t("kpilive.src_live") + source.slice("live connection".length);
  return source;
}

export type Tone = "good" | "warn" | "bad" | "neutral";

export function answer(t: Translate, c: LiveCheck): { text: string; tone: Tone } {
  const s = c.summary;
  if (!c.shifts.length) return { text: t("kpilive.none"), tone: "neutral" };
  if (!c.limits) return { text: t("kpilive.answer_no_limits", { compared: s.compared, missing: s.not_compared }), tone: "neutral" };
  const text = t("kpilive.answer", { inside: s.inside, shifts: s.shifts, outside: s.outside, missing: s.not_compared });
  return { text, tone: s.outside ? "bad" : s.not_compared ? "warn" : "good" };
}

export function statusText(t: Translate, s: LiveShift): string {
  if (s.status === "not_compared") return `${t("kpilive.not_compared")}: ${t(`kpilive.why_${s.not_compared_reason}`)}`;
  return t(`kpilive.status_${s.status}`);
}

export interface Listed { label: string; key: string; pair: LiveStopPair }

/** The largest stops nothing explains, across the shifts shown. */
export function largest(c: LiveCheck, n = 8): Listed[] {
  return c.shifts
    .flatMap((s) => s.unexplained_stops.map((pair, i) => ({ label: s.label, key: `${s.key}-${i}`, pair })))
    .sort((a, b) => Math.abs(b.pair.minutes) - Math.abs(a.pair.minutes))
    .slice(0, n);
}

/** A clock time in the line's time zone. */
export function clock(iso: string, zone: string, locale: string): string {
  return new Intl.DateTimeFormat(locale, { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: zone }).format(new Date(iso));
}

/** Their shift edge, typed as "HH:MM" on the line's clock, as the instant nearest our edge. */
export function theirEdge(ours: string, typed: string, zone: string): string {
  const [h, m] = typed.split(":").map(Number);
  const [oh, om] = clock(ours, zone, "en-GB").split(":").map(Number);
  let diff = h * 60 + m - (oh * 60 + om);
  if (diff > 720) diff -= 1440;
  if (diff < -720) diff += 1440;
  return new Date(Date.parse(ours) + diff * 60_000).toISOString();
}

/** The number typed in a box, or null when it is empty. */
export function typedNumber(text: string): number | null {
  const x = Number(text.replace(",", "."));
  return text.trim() === "" || !Number.isFinite(x) ? null : x;
}
