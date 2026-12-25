"use client";
/** The line's areas: the approved ones against today's machines, else the suggestion by the fixed rule. */
import { useEffect, useState } from "react";
import { resolveAreas, suggestAreas, AREAS_ABOVE, type Area } from "./areas";
import { getAreas, saveAreas, type SavedAreas } from "./areas-api";
import type { Layout } from "./types";

export function useAreas(lineId: string, order: ReadonlyArray<string>, layout: Layout | null) {
  const [saved, setSaved] = useState<SavedAreas | null>(null);
  const long = order.length > AREAS_ABOVE;
  useEffect(() => {
    if (!long) return;
    let alive = true;
    // Unread areas (offline, or the server is down) leave the suggestion, which is marked as not approved.
    getAreas(lineId).then((s) => { if (alive) setSaved(s); }, () => {});
    return () => { alive = false; };
  }, [lineId, long]);

  const approved = saved?.areas.length ? resolveAreas(order, saved.areas) : [];
  const areas = approved.length ? approved : suggestAreas(layout ?? { items: [], links: [] }, order);
  return {
    areas,
    approved: approved.length ? { by: saved!.approved_by_name } : null,
    approve: async (next: Area[]) => { setSaved(await saveAreas(lineId, next)); },
  };
}
