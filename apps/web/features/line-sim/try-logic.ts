/** Words for a try (brief 347). Every number is the engine's; this only rounds and phrases it. */
import { formatDate, formatNumber, type Locale, type Translate } from "../../lib/i18n/locale";
import { ratioText } from "../metric-source/format";
import type { ProjectEstimate, TryKind, TryNote, TryOut } from "./try-types";

export const MAX_TRIES = 3;
export const KINDS: TryKind[] = ["fewer_stops", "shorter_stop", "more_buffer"];
export const DEFAULT_AMOUNT: Record<TryKind, number> = { fewer_stops: 50, shorter_stop: 50, more_buffer: 500 };

/** Whole number, 1 to 100 percent or 1 to 100000 parts; null when it is neither. */
export function parseAmount(kind: TryKind, text: string): number | null {
  const n = Number(text);
  const max = kind === "more_buffer" ? 100_000 : 100;
  return text.trim() !== "" && Number.isInteger(n) && n >= 1 && n <= max ? n : null;
}

const point = (locale: Locale, v: number) => {
  const r = Math.round(v * 10) / 10;
  const text = formatNumber(locale, Math.abs(r), { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  return r > 0 ? `+${text}` : r < 0 ? `-${text}` : text;
};
const wholeMinutes = (locale: Locale, v: number) => formatNumber(locale, Math.round(Math.max(0, v)));

/** "+1.2 to +3.0"; one value when both ends print the same. */
export function points(locale: Locale, t: Translate, r: { p10: number; p90: number }): string {
  const lo = point(locale, r.p10), hi = point(locale, r.p90);
  return lo === hi ? lo : t("try_change.to", { lo, hi });
}

export function changeWords(t: Translate, x: { kind: TryKind; amount: number; station_name: string; reason: string | null }): string {
  return t(`try_change.change.${x.kind}`, { n: x.amount, station: x.station_name, reason: x.reason ?? "" });
}

/** The answer in one sentence with its range; null when there is no number. */
export function sentence(locale: Locale, t: Translate, a: TryOut): string | null {
  const e = a.estimate;
  if (!e) return null;
  const vars = { change: changeWords(t, { ...a, reason: a.reason ?? null }), range: points(locale, t, e.oee_points) };
  if (e.verdict !== "gain") return t(`try_change.answer.${e.verdict}`, vars);
  const lo = wholeMinutes(locale, e.minutes_per_week.p10), hi = wholeMinutes(locale, e.minutes_per_week.p90);
  return t("try_change.answer.gain", { ...vars, minutes: lo === hi ? lo : t("try_change.to", { lo, hi }) });
}

/** Which machine holds the line, and whether more work on this one stops paying. */
export function holderText(t: Translate, a: TryOut): string | null {
  const now = a.holds_now, next = a.holds_next, station = a.station_name;
  if (!now) return null;
  if (next && now.key === a.station_key) return t("try_change.next_stops_paying", { next: next.name, station });
  if (now.key !== a.station_key) return t("try_change.not_the_holder", { holder: now.name, station });
  return t("try_change.still_holds", { station });
}

export function noteText(locale: Locale, t: Translate, group: "missing" | "assumed", n: TryNote): string {
  const vars = Object.fromEntries(Object.entries(n.params ?? {}).map(([k, v]) =>
    [k, typeof v === "number" ? (k === "version" ? String(v) : formatNumber(locale, v)) : v]));
  return t(`try_change.${group}.${n.code}`, vars);
}

const day = (locale: Locale, iso: string) => formatDate(locale, `${iso.slice(0, 10)}T00:00:00Z`,
  { day: "numeric", month: "short", year: "numeric", hour: undefined, minute: undefined, timeZone: "UTC" });

/** Which readings and days the answer rests on. */
export function basisText(locale: Locale, t: Translate, a: Pick<TryOut, "basis" | "station_name" | "reason">): string[] {
  const b = a.basis;
  if (!b.first_day || !b.last_day) return [t("try_change.basis.none")];
  return [
    t("try_change.basis.days", { from: day(locale, b.first_day), to: day(locale, b.last_day) }),
    t("try_change.basis.production", { rows: formatNumber(locale, b.production_rows), days: formatNumber(locale, b.production_days) }),
    t("try_change.basis.stops", { n: b.stops, minutes: wholeMinutes(locale, b.stop_minutes), days: formatNumber(locale, b.stop_days),
      station: a.station_name, reason: a.reason ?? "" }),
  ];
}

/** Does the model reproduce what the line did? Shown only when it could be checked. */
export function checkText(locale: Locale, t: Translate, a: TryOut): { ok: boolean; text: string } | null {
  const c = a.calibration;
  if (!c || c.actual_oee == null || c.simulated_oee == null) return null;
  const ok = c.status === "calibrated";
  return { ok, text: t(ok ? "try_change.check.ok" : "try_change.check.off", { model: ratioText(c.simulated_oee), actual: ratioText(c.actual_oee) }) };
}

/** The measured side of a kept estimate. */
export function measuredText(locale: Locale, t: Translate, e: ProjectEstimate): string {
  const m = e.measured;
  if (!m) return t("try_change.measured.not_yet");
  if (m.delta_points == null) return t("try_change.measured.no_number", { reason: m.reason ?? "" });
  return t("try_change.measured.value", { points: point(locale, m.delta_points),
    before: t("try_change.to", { lo: day(locale, m.before_start), hi: day(locale, m.before_end) }),
    after: t("try_change.to", { lo: day(locale, m.after_start), hi: day(locale, m.after_end) }) });
}
