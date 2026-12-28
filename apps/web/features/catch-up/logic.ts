/** The line's "catching up" sentence (brief 363): how far the numbers have got and, only when the server has a
 *  measured rate, about how long is left. */
import type { Locale, Translate } from "@/lib/i18n";

export interface CatchUp {
  catching_up: boolean;
  values_up_to: string | null;
  seconds_left: number | null;
}

/** "Saturday 14:00"; with the date once a weekday name alone could mean two days. */
export function when(iso: string, locale: Locale, now: Date = new Date(), timeZone?: string): string {
  const at = new Date(iso);
  const old = now.getTime() - at.getTime() > 6 * 86_400_000;
  return new Intl.DateTimeFormat(locale === "es" ? "es" : "en-GB", {
    weekday: "long", ...(old ? { day: "numeric", month: "long" } : {}), hour: "2-digit", minute: "2-digit", hour12: false, timeZone,
  }).format(at).replace(/,/g, "");
}

export function timeLeft(seconds: number, t: Translate): string {
  if (seconds < 3600) {
    const n = Math.max(1, Math.ceil(seconds / 60));
    return n === 1 ? t("catch_up.minute") : t("catch_up.minutes", { n });
  }
  const n = Math.round(seconds / 3600);
  return n === 1 ? t("catch_up.hour") : t("catch_up.hours", { n });
}

export function sentence(c: CatchUp, t: Translate, locale: Locale, now: Date = new Date(), timeZone?: string): string | null {
  if (!c.catching_up || !c.values_up_to) return null;
  const first = t("catch_up.line", { when: when(c.values_up_to, locale, now, timeZone) });
  return c.seconds_left == null ? first : `${first} ${timeLeft(c.seconds_left, t)}`;
}
