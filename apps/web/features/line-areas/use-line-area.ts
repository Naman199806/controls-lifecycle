"use client";
/** The one place a page learns which area it shows (brief 346). The choice is `?area=` in the address, so a link
 *  opens the same view. Read from window.location (no Suspense needed) and written with history.replaceState. */
import { useCallback, useEffect, useState, useSyncExternalStore } from "react";
import { getAreaFilter } from "./api";
import { chosen, NOTHING, pathWithArea, WHOLE, type AreaFilterData, type AreaScope } from "./logic";

const EVENT = "racklore:area";
function subscribe(cb: () => void) {
  window.addEventListener(EVENT, cb);
  window.addEventListener("popstate", cb);
  return () => { window.removeEventListener(EVENT, cb); window.removeEventListener("popstate", cb); };
}

export function useAreaParam(): string | null {
  return useSyncExternalStore(subscribe, () => new URLSearchParams(window.location.search).get("area"), () => null);
}

/** A page that is not a line's own (tickets, a department board) keeps its chosen line in the address too. */
export function useLineParam(): [string | null, (lineId: string | null) => void] {
  const line = useSyncExternalStore(subscribe, () => new URLSearchParams(window.location.search).get("line"), () => null);
  const set = useCallback((lineId: string | null) => {
    const q = new URLSearchParams(window.location.search);
    q.delete("area");                                       // an area belongs to one line
    if (lineId) q.set("line", lineId); else q.delete("line");
    window.history.replaceState(null, "", `${window.location.pathname}${q.size ? `?${q}` : ""}`);
    window.dispatchEvent(new Event(EVENT));
  }, []);
  return [line, set];
}

export interface LineArea {
  data: AreaFilterData;
  /** Null = the whole line (also while loading, and where areas are not offered). */
  scope: AreaScope | null;
  /** True once it is known what to show: load numbers then, so a filtered page never flashes the whole line's. */
  ready: boolean;
  /** What to send the API as `area`. */
  area: string | undefined;
  pick: (areaId: string | null) => void;
}

export function useLineArea(lineId: string | null | undefined): LineArea {
  const param = useAreaParam();
  const [got, setGot] = useState<{ line: string; data: AreaFilterData } | null>(null);
  useEffect(() => {
    if (!lineId) return;
    let live = true;
    // A line whose areas cannot be read shows as the whole line: the pages keep working.
    getAreaFilter(lineId).then((d) => d, () => NOTHING).then((data) => { if (live) setGot({ line: lineId, data }); });
    return () => { live = false; };
  }, [lineId]);
  const data = got && got.line === lineId ? got.data : NOTHING;
  const ready = !lineId || got?.line === lineId;
  const scope = chosen(data, param);
  const myArea = data.my_area;
  const pick = useCallback((areaId: string | null) => {
    const next = areaId ?? (myArea ? WHOLE : null);
    window.history.replaceState(null, "", pathWithArea(window.location.pathname, window.location.search, next));
    window.dispatchEvent(new Event(EVENT));
  }, [myArea]);
  return { data, scope, ready, area: scope?.id, pick };
}
