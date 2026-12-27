"use client";
import { API_CONFIGURED } from "@/lib/api";
import { SAMPLE_LABEL } from "../demo";

/**
 * "Sample plant" on every screen of the offline demo (brief 286), so nobody mistakes the numbers for a customer's.
 * It sits in a bottom corner, over content that scrolls: at the top it covered the Capture button and the phone's counters.
 * Shown only when no API is configured: with a real API the data is the signed-in tenant's own.
 */
export function SamplePlantBadge() {
  if (API_CONFIGURED) return null;
  return (
    <p data-testid="sample-plant-badge"
      className="pointer-events-none fixed bottom-[calc(4.5rem+env(safe-area-inset-bottom))] left-3 z-20 md:bottom-2 md:left-auto md:right-3 rounded-full border border-line bg-surface px-2.5 py-0.5 text-xs font-medium text-ink-muted shadow-pop">
      {SAMPLE_LABEL}
    </p>
  );
}
