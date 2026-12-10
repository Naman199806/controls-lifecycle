/**
 * Machine › Now (brief 143): stops on this machine over the last 30 days, as one small chart. A stop is a failure
 * work order from the plant's CMMS (the brief 141 rule) or a stop logged here as an incident. An incident that
 * starts within an hour of a failure work order's opening is the same stop and counts once. Pure: unit-tested.
 */
import type { Incident } from "../incidents/types";
import type { WorkOrder } from "../work-orders/types";

const DAY = 86_400_000;
const SAME_STOP_MS = 60 * 60_000;

export interface StopDay { day: string; stops: number; minutes: number }
export interface StopSeries { days: StopDay[]; stops: number; minutes: number; since: string; until: string }

const utcDay = (t: number) => { const d = new Date(t); return Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate()); };

export function stopsPerDay(src: { workOrders?: WorkOrder[]; incidents?: Incident[] }, today: Date | string, days = 30): StopSeries {
  const end = utcDay(new Date(today).getTime());
  const start = end - (days - 1) * DAY;
  const out: StopDay[] = Array.from({ length: days }, (_, i) => ({ day: new Date(start + i * DAY).toISOString().slice(0, 10), stops: 0, minutes: 0 }));
  const add = (t: number, minutes: number) => {
    const i = Math.round((utcDay(t) - start) / DAY);
    if (i < 0 || i >= days) return;
    out[i].stops += 1;
    out[i].minutes += Math.max(0, minutes);
  };
  const woTimes: number[] = [];
  for (const w of src.workOrders ?? []) {
    if (!w.is_failure && w.type !== "corrective") continue;
    const t = Date.parse(w.opened_at);
    if (Number.isNaN(t)) continue;
    woTimes.push(t);
    add(t, w.downtime_minutes ?? 0);
  }
  for (const i of src.incidents ?? []) {
    const t = Date.parse(i.started_at);
    if (Number.isNaN(t) || woTimes.some((w) => Math.abs(w - t) <= SAME_STOP_MS)) continue;
    const endAt = Date.parse(i.resolved_at ?? i.closed_at ?? "");
    add(t, Number.isNaN(endAt) ? 0 : (endAt - t) / 60_000);
  }
  for (const d of out) d.minutes = Math.round(d.minutes);
  return {
    days: out, stops: out.reduce((n, d) => n + d.stops, 0), minutes: out.reduce((n, d) => n + d.minutes, 0),
    since: out[0].day, until: out[out.length - 1].day,
  };
}
