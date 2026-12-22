/**
 * Last data a floor page showed (brief 294): the page keeps it with the time it was fresh, so offline it can say
 * "Offline, showing 10:42" and show that data instead of an empty page. Pure helpers here; storage is in store.ts.
 */
import { translator, intlTag, type Locale, type Translate } from "../../lib/i18n/index";

export interface Snapshot<T> { savedAt: string; data: T }

const EN = translator("en");

export const SNAPSHOT_MAX_AGE_MS = 7 * 24 * 3_600_000;           // a week-old page is more confusing than empty

export function makeSnapshot<T>(data: T, now: Date = new Date()): Snapshot<T> {
  return { savedAt: now.toISOString(), data };
}

export function validSnapshot<T>(raw: unknown, now: Date = new Date()): Snapshot<T> | null {
  if (!raw || typeof raw !== "object") return null;
  const s = raw as Snapshot<T>;
  const t = typeof s.savedAt === "string" ? Date.parse(s.savedAt) : NaN;
  if (Number.isNaN(t) || now.getTime() - t > SNAPSHOT_MAX_AGE_MS || !("data" in s)) return null;
  return s;
}

export const hhmm = (iso: string): string => {
  const d = new Date(iso);
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
};

/** The line under the page header. Empty while online and fresh. A snapshot from another day says so. */
export function offlineLine(o: { online: boolean; savedAt: string | null; now?: Date }, t: Translate = EN, locale: Locale = "en"): string {
  if (o.online) return "";
  if (!o.savedAt) return t("offline.nothing_saved");
  const now = o.now ?? new Date();
  const sameDay = new Date(o.savedAt).toDateString() === now.toDateString();
  const day = new Date(o.savedAt).toLocaleDateString(locale === "en" ? "en-GB" : intlTag(locale), { day: "numeric", month: "short" });
  return t("offline.showing", { time: sameDay ? hhmm(o.savedAt) : `${day} ${hhmm(o.savedAt)}` });
}

/** Data older than `maxMs` is "stale" (kiosk screens): shown, but marked. */
export function isStaleAt(savedAt: string | null, now: number, maxMs: number): boolean {
  if (!savedAt) return true;
  const t = Date.parse(savedAt);
  return Number.isNaN(t) || now - t > maxMs;
}
