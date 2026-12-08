"use client";
/**
 * Voice as a floating button (brief 103): bottom right on line and machine pages (all widths) and on any
 * page at phone width. Opens voice mode for the current line (a machine's line), or the line picker.
 * Hidden on the voice pages themselves. Sits above the phone bottom bar.
 */
import Link from "next/link";
import { cx } from "@/components/ui/primitives";

export function voiceHref(lineId: string | null | undefined): string {
  return lineId ? `/voice/${encodeURIComponent(lineId)}` : "/voice";
}

export function VoiceFab({ lineId, onHub, pathname }: { lineId: string | null; onHub: boolean; pathname: string }) {
  if (pathname === "/voice" || pathname.startsWith("/voice/")) return null;
  return (
    <Link href={voiceHref(lineId)} aria-label={lineId ? "Voice mode for this line" : "Voice mode"} title="Voice mode"
      data-shell-chrome
      className={cx(
        "fixed bottom-20 right-4 z-30 grid size-14 place-items-center rounded-full bg-accent text-accent-ink shadow-pop",
        "hover:brightness-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2 print:hidden",
        "md:bottom-6 md:right-6", !onHub && "md:hidden",
      )}>
      <svg viewBox="0 0 16 16" aria-hidden className="size-6" fill="none" stroke="currentColor" strokeWidth={1.4} strokeLinecap="round" strokeLinejoin="round">
        <path d="M8 1.75a2 2 0 0 0-2 2v4a2 2 0 0 0 4 0v-4a2 2 0 0 0-2-2zM3.75 7.5a4.25 4.25 0 0 0 8.5 0M8 11.75v2.5M5.75 14.25h4.5" />
      </svg>
    </Link>
  );
}
