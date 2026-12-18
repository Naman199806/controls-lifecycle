"use client";
/**
 * The one + button on phones (brief 256, was the voice button of brief 103): bottom right, above the phone bar, on any
 * page. It opens the capture sheet (Stop, Fault, Idea, Note, Photo); voice mode is one tap inside it. On desktop the +
 * lives in the top bar (NewTicketButton), so this is hidden from md up. Also mounts the capture sheet, toasts and the
 * "sending when online" badge once for the whole shell. Hidden on the voice pages themselves.
 */
import { cx } from "@/components/ui/primitives";
import { lazy, Suspense, useSyncExternalStore } from "react";
import { openCapture } from "@/features/capture/capture-state";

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
  const onVoice = pathname === "/voice" || pathname.startsWith("/voice/");
  const mounted = useMounted();
  return (
    <>
      {mounted && <Suspense fallback={null}><CaptureHost pathname={pathname} lineId={lineId} /></Suspense>}
      {!onVoice && (
        <button type="button" onClick={() => openCapture()} aria-label="Capture" title="Capture a stop, fault, idea, note or photo" data-shell-chrome data-capture-fab
          className={cx(
            "fixed bottom-20 right-4 z-30 grid size-14 place-items-center rounded-full bg-accent text-accent-ink shadow-pop md:hidden",
            "hover:brightness-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2 print:hidden",
          )}>
          <svg viewBox="0 0 16 16" aria-hidden className="size-6" fill="none" stroke="currentColor" strokeWidth={1.6} strokeLinecap="round"><path d="M8 2.5v11M2.5 8h11" /></svg>
        </button>
      )}
    </>
  );
}
