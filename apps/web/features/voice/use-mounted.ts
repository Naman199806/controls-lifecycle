import { useSyncExternalStore } from "react";

const noop = () => () => undefined;

/** False while rendering on the server and during hydration, true afterwards. Gates browser-only lazy imports (brief 265). */
export function useMounted(): boolean {
  return useSyncExternalStore(noop, () => true, () => false);
}
