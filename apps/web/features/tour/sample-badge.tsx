"use client";
import { API_CONFIGURED } from "@/lib/api";
import { SAMPLE_LABEL } from "../demo";

/**
 * "Sample plant" on every screen of the offline demo (brief 286), so nobody mistakes the numbers for a customer's.
 * On a phone it sits in the empty middle of the top bar (brief 375: lower down it covered text and buttons); wider, in
 * the bottom corner.
 * Shown only when no API is configured: with a real API the data is the signed-in tenant's own.
 */
export function SamplePlantBadge() {
  if (API_CONFIGURED) return null;
  return (
    <p data-testid="sample-plant-badge"
      className="pointer-events-none fixed left-1/2 top-4 z-30 -translate-x-1/2 whitespace-nowrap md:bottom-2 md:left-auto md:right-3 md:top-auto md:z-20 md:translate-x-0 rounded-full border border-line bg-surface px-2.5 py-0.5 text-xs font-medium text-ink-muted shadow-pop">
      {SAMPLE_LABEL}
    </p>
  );
}
