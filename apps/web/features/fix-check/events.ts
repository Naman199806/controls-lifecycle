/**
 * The stop log for one machine, as the fix check reads it: failure work orders from the plant's CMMS plus stops
 * logged here. Same one-stop rule as the machine's Now chart: an incident that starts within an hour of a failure
 * work order is the same stop and counts once. Pure: unit-tested.
 */
import type { Incident } from "../incidents/types";
import type { WorkOrder } from "../work-orders/types";
import type { StopEvent } from "./check";

const SAME_STOP_MS = 60 * 60_000;

export function toStopEvents(workOrders: WorkOrder[], incidents: Incident[]): StopEvent[] {
  const out: StopEvent[] = [];
  const times: number[] = [];
  for (const w of workOrders) {
    if (!w.is_failure && w.type !== "corrective") continue;
    const t = Date.parse(w.opened_at);
    if (Number.isNaN(t)) continue;
    times.push(t);
    out.push({ at: w.opened_at, minutes: w.downtime_minutes ?? 0, faults: [w.failure_code, w.description].filter((x): x is string => !!x) });
  }
  for (const i of incidents) {
    const t = Date.parse(i.started_at);
    if (Number.isNaN(t) || times.some((w) => Math.abs(w - t) <= SAME_STOP_MS)) continue;
    const end = Date.parse(i.resolved_at ?? i.closed_at ?? "");
    out.push({ at: i.started_at, minutes: Number.isNaN(end) ? 0 : Math.max(0, (end - t) / 60_000), faults: [i.fault_code, i.title].filter((x): x is string => !!x) });
  }
  return out;
}
