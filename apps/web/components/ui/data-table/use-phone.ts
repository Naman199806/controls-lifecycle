"use client";
import { useSyncExternalStore } from "react";

const QUERY = "(max-width: 639.98px)";
const subscribe = (cb: () => void) => {
  const m = window.matchMedia(QUERY);
  m.addEventListener("change", cb);
  return () => m.removeEventListener("change", cb);
};
/** True below 640 px. The server and the first paint assume a wide screen; only one layout is ever in the page. */
export function useIsPhone(): boolean {
  return useSyncExternalStore(subscribe, () => window.matchMedia(QUERY).matches, () => false);
}
