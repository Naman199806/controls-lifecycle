"use client";
/** A quiet "Reconnecting…" bar while the browser has no network (brief 188). It leaves on its own when the
 *  connection returns, and tells the page to refresh its reads (`racklore:online` event is not needed:
 *  pages retry on the next request, and GETs already retry with backoff). */
import { useEffect, useSyncExternalStore } from "react";
import { useShellT } from "@/lib/i18n/shell";

function subscribe(notify: () => void) {
  window.addEventListener("online", notify);
  window.addEventListener("offline", notify);
  return () => {
    window.removeEventListener("online", notify);
    window.removeEventListener("offline", notify);
  };
}
const getOnline = () => navigator.onLine;
const getServerOnline = () => true;

export function useOnline(): boolean {
  return useSyncExternalStore(subscribe, getOnline, getServerOnline);
}

export function OfflineBar() {
  const online = useOnline();
  const { t } = useShellT();
  useEffect(() => { void import("./register-sw").then((m) => m.registerWhenIdle()); }, []);   // brief 294: after idle, as its own chunk
  if (online) return null;
  return (
    <div role="status" aria-live="polite" data-offline-bar
      className="fixed inset-x-0 bottom-16 z-50 border-t border-line bg-surface px-4 py-2 text-center text-xs text-ink-muted shadow-pop md:bottom-auto md:top-0 md:border-b md:border-t-0">
      <span aria-hidden className="mr-2 inline-block h-2 w-2 rounded-full bg-accent align-middle" />
      {t("shell.reconnecting")}
    </div>
  );
}
