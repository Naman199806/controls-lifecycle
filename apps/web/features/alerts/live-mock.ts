/** Sample data for live alerts when no API is configured (brief 290). A stop on the sample Filler raises one alert;
 *  "Restart the Filler" (sample only) clears its cause so you can watch open, acknowledged, resolved. Sample data only. */
import type { LiveAlert, LiveAlertAction, LiveAlerts, LiveWeekly } from "./live-types";

const minsAgo = (m: number) => new Date(Date.now() - m * 60_000).toISOString();
let stopped = true;
let acked = false;
let snoozedUntil: number | null = null;
let notUseful = false;
const handled = { acknowledged: 0, snoozed: 0, not_useful: 0 };

export function resetLiveMock(): void {
  stopped = true; acked = false; snoozedUntil = null; notUseful = false;
  handled.acknowledged = 0; handled.snoozed = 0; handled.not_useful = 0;
}

export function restartSampleFiller(): void { stopped = false; }

export function mockLiveAlerts(lineId: string): LiveAlerts {
  const hidden = notUseful || (snoozedUntil != null && snoozedUntil > Date.now());
  const alerts: LiveAlert[] = [];
  if (stopped && !hidden) {
    alerts.push({
      id: `long_stop:${lineId}:filler|Bottle jam`, kind: "long_stop", label: "Stopped longer than usual",
      title: "Filler stopped 34 min: Bottle jam", state: acked ? "acknowledged" : "open", count: 4,
      first_at: minsAgo(19), last_at: minsAgo(1), value: 34, threshold: 12, unit: "minute",
      why: "Filler has been stopped for Bottle jam for 34 min; usual longest is 12 min.", source_id: "LIVE-STOP-1",
      source: "90th percentile of 23 stops for Bottle jam in the last 4 weeks (12 min)", link: "/machines",
      department: "maintenance", sent_to: ["Maya Maintenance"], snoozed_until: null,
    });
  } else if (!stopped && !hidden && acked) {
    alerts.push({
      id: `long_stop:${lineId}:filler|Bottle jam`, kind: "long_stop", label: "Stopped longer than usual",
      title: "Filler stopped 34 min: Bottle jam", state: "resolved", count: 4, first_at: minsAgo(19), last_at: minsAgo(1),
      value: 34, threshold: 12, unit: "minute", why: "Filler was stopped for Bottle jam; it is running again.", source_id: "LIVE-STOP-1",
      source: "90th percentile of 23 stops for Bottle jam in the last 4 weeks (12 min)", link: "/machines",
      department: "maintenance", sent_to: ["Maya Maintenance"], snoozed_until: null,
    });
  }
  return { line_id: lineId, as_of: new Date().toISOString(), shift: "A", alerts, sample: true, nobody_on_shift: [],
    quiet_note: alerts.length ? "One alert per cause per hour. Snooze or mark not useful and it stays quiet for you." : "Nothing needs a look right now." };
}

export function mockAct(action: LiveAlertAction, hours?: number): void {
  if (action === "acknowledge") { acked = true; handled.acknowledged += 1; }
  if (action === "snooze") { snoozedUntil = Date.now() + (hours ?? 1) * 3600_000; handled.snoozed += 1; }
  if (action === "not_useful") { notUseful = true; handled.not_useful += 1; }
}

export function mockWeekly(): LiveWeekly {
  const total = handled.acknowledged + handled.snoozed + handled.not_useful;
  const pct = total ? Math.round((100 * handled.acknowledged) / total) : 0;
  return {
    handled: total, acknowledged: handled.acknowledged, snoozed: handled.snoozed, not_useful: handled.not_useful,
    line: total ? `${total} alerts handled this week: ${handled.acknowledged} acted on (${pct}%)${handled.snoozed ? `, ${handled.snoozed} snoozed` : ""}${handled.not_useful ? `, ${handled.not_useful} not useful` : ""}.` : "No alerts handled this week.",
    useful_pct: total ? Math.round(1000 * (1 - handled.not_useful / total)) / 10 : 100,
  };
}
