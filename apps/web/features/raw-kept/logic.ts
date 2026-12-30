import type { Removed } from "./api";

/** The connections whose removed values reach into what a page shows from `since` on (all of them without one). */
export function reaching(items: Removed["items"], since?: string | null, connectionId?: string): Removed["items"] {
  return items.filter((i) => (!connectionId || i.connection_id === connectionId)
    && (!since || Date.parse(i.removed_before) > Date.parse(since)));
}

export const day = (iso: string, locale: string) =>
  new Date(iso).toLocaleDateString(locale === "es" ? "es" : "en-GB", { day: "numeric", month: "short", year: "numeric" });
