/** The last 20 questions of one line, kept in this browser (the question and its answer; nothing is sent anywhere).
 *  A server-side history can replace this later without touching the page. */
import { useMemo, useSyncExternalStore } from "react";
import { historyKey, parseHistory, pushHistory } from "./logic";
import type { HistoryEntry } from "./types";

const CHANGED = "rl-ask-history";

function read(lineId: string): string {
  try { return window.localStorage.getItem(historyKey(lineId)) ?? ""; } catch { return ""; }
}

/** Remember one answered question (newest first, at most 20) and tell every `useHistory` of the line. */
export function remember(lineId: string, entry: HistoryEntry): void {
  const next = pushHistory(parseHistory(read(lineId)), entry);
  try { window.localStorage.setItem(historyKey(lineId), JSON.stringify(next)); } catch { /* full or blocked: keep going */ }
  window.dispatchEvent(new Event(CHANGED));
}

export function useHistory(lineId: string): HistoryEntry[] {
  const raw = useSyncExternalStore(
    (cb) => { window.addEventListener(CHANGED, cb); window.addEventListener("storage", cb); return () => { window.removeEventListener(CHANGED, cb); window.removeEventListener("storage", cb); }; },
    () => read(lineId), () => "");
  return useMemo(() => parseHistory(raw), [raw]);
}
