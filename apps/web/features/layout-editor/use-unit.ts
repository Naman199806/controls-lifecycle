"use client";
/** The person's choice of metres or feet, kept in this browser (brief 349). */
import { useSyncExternalStore } from "react";
import type { Unit } from "./units";

const KEY = "rl.lengthUnit", CHANGED = "rl:length-unit";
let held: Unit = "m";   // for a browser that refuses storage

const read = (): Unit => {
  try { return window.localStorage.getItem(KEY) === "ft" ? "ft" : "m"; } catch { return held; }
};
const watch = (l: () => void) => { window.addEventListener(CHANGED, l); return () => window.removeEventListener(CHANGED, l); };

export function setUnit(u: Unit) {
  held = u;
  try { window.localStorage.setItem(KEY, u); } catch {}
  window.dispatchEvent(new Event(CHANGED));
}

export const useUnit = (): Unit => useSyncExternalStore(watch, read, () => "m");
