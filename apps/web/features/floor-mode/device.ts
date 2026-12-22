"use client";
/** This device's floor settings as React state (brief 304). The same saved value the floor app's switches use. */
import { useCallback, useSyncExternalStore } from "react";
import { emitChoice } from "../../lib/settings-choice";
import { DISPLAY_KEY, parseDisplay } from "../floor/display";
import { GLOVE_CHOSEN_KEY, offFloor } from "./prefs";

const EVENT = "racklore:floor-mode";
const read = (key: string) => { try { return window.localStorage.getItem(key); } catch { return null; } };
const snapshot = () => { const v = offFloor(read(DISPLAY_KEY), read(GLOVE_CHOSEN_KEY)); return `${v.glove ? 1 : 0}${v.contrast ? 1 : 0}`; };
function subscribe(cb: () => void) {
  window.addEventListener("storage", cb);
  window.addEventListener(EVENT, cb);
  return () => { window.removeEventListener("storage", cb); window.removeEventListener(EVENT, cb); };
}

/** The saved settings changed under us (the account's arrived, brief 319): draw again. */
export function refreshDeviceMode(): void {
  window.dispatchEvent(new Event(EVENT));
}

/** Call after a person switches glove mode, wherever the switch is. */
export function markGloveChosen(): void {
  try { window.localStorage.setItem(GLOVE_CHOSEN_KEY, "1"); } catch { /* private mode */ }
}

export function useDeviceMode(): { glove: boolean; contrast: boolean; set(next: { glove?: boolean; contrast?: boolean }): void } {
  const [g, c] = useSyncExternalStore(subscribe, snapshot, () => "00");
  const set = useCallback((next: { glove?: boolean; contrast?: boolean }) => {
    try {
      const d = parseDisplay(read(DISPLAY_KEY));
      if (next.glove !== undefined) markGloveChosen();
      window.localStorage.setItem(DISPLAY_KEY, JSON.stringify({ ...d, ...next }));
    } catch { /* private mode: nothing to keep */ }
    refreshDeviceMode();
    emitChoice({ ...(next.glove !== undefined && { glove: next.glove }), ...(next.contrast !== undefined && { glare: next.contrast }) });
  }, []);
  return { glove: g === "1", contrast: c === "1", set };
}
