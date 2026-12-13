/**
 * Offline demo only: the stop log for the demo line's losses (synthetic). The week's stops per machine and fault
 * (DEMO_LOSSES, the same list the Overview's Biggest loss reads) are spread over the days before `today`, so a fix made
 * from the demo's biggest loss has a "before" to compare. The live app never calls this; it reads the real stop log.
 */
import { DEMO_LOSSES } from "../../lib/mock/demo-line";
import type { StopEvent } from "./check";

const DAY = 86_400_000;

export function demoStopEvents(machineId: string, today: string | Date): StopEvent[] {
  const end = Date.UTC(new Date(today).getUTCFullYear(), new Date(today).getUTCMonth(), new Date(today).getUTCDate());
  return DEMO_LOSSES.filter((l) => l.machine_id === machineId).flatMap((l) =>
    Array.from({ length: l.stops }, (_, i) => ({
      at: new Date(end - (1 + i) * DAY + 8 * 3_600_000).toISOString(),
      minutes: Math.round(l.minutes / Math.max(1, l.stops)),
      faults: [l.code, l.label, l.fault].filter((x): x is string => !!x),
    })));
}
