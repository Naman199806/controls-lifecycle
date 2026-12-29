"use client";
/**
 * Mounts the capture sheet, toasts and the "sending when online" badge once for the whole shell (brief 256). The button
 * that opens it: on phones the round + in the bottom bar (brief 375), on desktop the top bar's NewTicketButton.
 */
import { lazy, Suspense, useSyncExternalStore } from "react";

/* The sheet, toasts and offline badge load after first paint: they are not on screen until used (bundle budget,
 * docs/perf.md). React.lazy behind a mounted flag, not next/dynamic with ssr:false, which breaks Next's instant-UI
 * validation of the shell on every route. */
const CaptureHost = lazy(() => import("@/features/capture/quick-capture").then((m) => ({ default: m.CaptureHost })));

const noSubscribe = () => () => {};
/** False on the server and during hydration, true in the browser afterwards. */
function useMounted(): boolean {
  return useSyncExternalStore(noSubscribe, () => true, () => false);
}

export function voiceHref(lineId: string | null | undefined): string {
  return lineId ? `/voice/${encodeURIComponent(lineId)}` : "/voice";
}

export function VoiceFab({ lineId, pathname }: { lineId: string | null; onHub?: boolean; pathname: string }) {
  const mounted = useMounted();
  return mounted ? <Suspense fallback={null}><CaptureHost pathname={pathname} lineId={lineId} /></Suspense> : null;
}
