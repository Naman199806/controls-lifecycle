/** Adoption funnel services (brief 192). No events table exists yet, so offline (and for now always) the funnel is the
 *  sample plus whatever this browser recorded. Read-only toward plant systems. */
import { API_CONFIGURED } from "@/lib/api";
import { sampleEvents } from "./mock";
import { localEase, localEvents } from "./store";
import type { EaseAnswer, FunnelEvent } from "./types";

const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

export interface FunnelData { events: FunnelEvent[]; ease: EaseAnswer[]; sample: boolean }

export async function getFunnelData(now: Date = new Date()): Promise<FunnelData> {
  if (API_CONFIGURED) return { events: [], ease: [], sample: false };
  await pause(150);
  return { events: [...sampleEvents(now), ...localEvents()], ease: localEase(), sample: true };
}
