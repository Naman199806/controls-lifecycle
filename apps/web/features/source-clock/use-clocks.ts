"use client";
/** The clocks of a line or a machine, asked again every minute while the page is seen. Empty while unknown, and when
 *  the question cannot be answered: the page's own states say what went wrong. */
import { useCallback, useEffect, useState } from "react";
import { getClocks } from "./api";
import type { Clock } from "./types";

const EVERY_MS = 60_000;
const NONE: Clock[] = [];

export function useClocks({ lineId, machineId }: { lineId?: string; machineId?: string }) {
  const [got, setGot] = useState<{ key: string; items: Clock[] } | null>(null);
  const [asked, setAsked] = useState(0);
  const key = `${lineId ?? ""}|${machineId ?? ""}`;
  useEffect(() => {
    if (!lineId && !machineId) return;
    let live = true;
    const ask = () => {
      if (document.visibilityState === "hidden") return;
      getClocks({ lineId, machineId }).then((items) => { if (live) setGot({ key, items }); }, () => {});
    };
    ask();
    const timer = window.setInterval(ask, EVERY_MS);
    return () => { live = false; window.clearInterval(timer); };
  }, [key, lineId, machineId, asked]);
  const reload = useCallback(() => setAsked((n) => n + 1), []);
  return { clocks: got?.key === key ? got.items : NONE, reload };
}
