"use client";
/** The plant's own drawing behind a layout, with its on/off switch (kept in this browser). */
import { useEffect, useState, useSyncExternalStore } from "react";
import { getBackground } from "./api";
import { planHref, underlayBox } from "./logic";
import type { Background, Underlay } from "./types";

const KEY = "cl.floor-plan-hidden";
const listeners = new Set<() => void>();
const subscribe = (l: () => void) => { listeners.add(l); return () => void listeners.delete(l); };
const hidden = () => { try { return window.localStorage.getItem(KEY) === "1"; } catch { return false; } };

function setHidden(value: boolean) {
  try { window.localStorage.setItem(KEY, value ? "1" : "0"); } catch {}
  listeners.forEach((l) => l());
}

export interface FloorPlan { available: boolean; shown: boolean; failed: boolean; toggle: () => void; underlay: Underlay | null }

export function useFloorPlan(lineId: string, background: Background | null | undefined): FloorPlan {
  const off = useSyncExternalStore(subscribe, hidden, () => false);
  const id = background?.document_id ?? null;
  const [got, setGot] = useState<{ id: string; svg: string | null } | null>(null);
  useEffect(() => {
    if (!id) return;
    let live = true;
    getBackground(lineId, id).then((svg) => { if (live) setGot({ id, svg }); }, () => { if (live) setGot({ id, svg: null }); });
    return () => { live = false; };
  }, [lineId, id]);
  const svg = got && got.id === id ? got.svg : null;
  const href = svg ? planHref(svg) : null;
  const box = svg && background ? underlayBox(svg, background) : null;
  return {
    available: !!id, shown: !off, failed: !!got && got.id === id && got.svg === null, toggle: () => setHidden(!off),
    underlay: !off && href && box ? { href, ...box } : null,
  };
}
