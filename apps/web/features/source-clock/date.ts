import type { Locale } from "@/lib/i18n";

export const dateTime = (iso: string, locale: Locale, timeZone?: string) =>
  new Intl.DateTimeFormat(locale === "es" ? "es" : "en-GB", {
    day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false, timeZone,
  }).format(new Date(iso));
