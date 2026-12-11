/**
 * The demo line "Filler line 1": the few facts several offline pages show, kept in ONE place so they cannot
 * disagree (brief 167). Open stops are read by the incident list / Work page and by the line Overview; the loss list
 * is read by Home's cockpit and the Overview's Biggest loss; the impact windows come from `features/impact/demo`
 * (the tested mirror of `rules.impact`), which Results and the Overview's three key numbers both read.
 */
import { DEMO_IMPACT } from "../../features/impact/demo";
import { DEMO_LINE_KPIS } from "../../features/kpis/demo-data";
import { rankFixFirst, type LossCandidate } from "../../features/focus/fix-first";

export interface DemoOpenStop {
  id: string; title: string; severity: number; status: "open"; started_at: string;
  machine_id: string; machine: string; fault_code: string;
}

/** The demo line's open stops (one: the filler's infeed jam, 52 minutes old at `nowMs`). */
export function demoOpenStops(nowMs: number = Date.now()): DemoOpenStop[] {
  return [{
    id: "inc-demo-open", title: "Filler PLC cell faulted: infeed jam", severity: 1, status: "open",
    started_at: new Date(nowMs - 52 * 60_000).toISOString(), machine_id: "mach-filler", machine: "Filler PLC cell", fault_code: "F-231",
  }];
}

/** The loss window both Home and the Overview name: the generated KPI week (7 days). */
export const DEMO_LOSS_WINDOW = {
  since: DEMO_LINE_KPIS.window.start.slice(0, 10),
  until: DEMO_LINE_KPIS.window.end.slice(0, 10),
  days: Math.round(DEMO_LINE_KPIS.window.days),
};

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export function shortDay(iso: string): string {
  const [, m, d] = iso.slice(0, 10).split("-").map(Number);
  return `${d} ${MONTHS[m - 1]}`;
}
export const DEMO_LOSS_WINDOW_TEXT = `${shortDay(DEMO_LOSS_WINDOW.since)} to ${shortDay(DEMO_LOSS_WINDOW.until)}`;

export interface DemoLoss extends LossCandidate { label: string; code: string | null; machine_href: string | null }

/** The week's losses by machine and fault, already ranked by the one "what to fix first" function. */
export const DEMO_LOSSES: DemoLoss[] = rankFixFirst(DEMO_LINE_KPIS.top_losses.map((l) => ({
  key: l.key, machine_id: l.machine_id, machine: l.machine_name ?? "Line", fault: l.reason_text ?? l.label, stops: l.events, minutes: l.minutes,
  last_stop: DEMO_LOSS_WINDOW.until, label: l.reason_text ?? l.label, code: l.reason_code ?? null, machine_href: l.machine_href ?? null,
})));

/** The pilot windows both Results and the Overview's key numbers name (rules.impact, brief 140). */
export const DEMO_PILOT_WINDOWS = {
  baseline: { since: DEMO_IMPACT.baseline.start, until: DEMO_IMPACT.baseline.end, days: DEMO_IMPACT.baseline.days, stops: DEMO_IMPACT.baseline.stops },
  pilot: { since: DEMO_IMPACT.pilot.start, until: DEMO_IMPACT.pilot.end, days: DEMO_IMPACT.pilot.days, stops: DEMO_IMPACT.pilot.stops },
  baseline_text: `${shortDay(DEMO_IMPACT.baseline.start)} to ${shortDay(DEMO_IMPACT.baseline.end)}`,
  pilot_text: `${shortDay(DEMO_IMPACT.pilot.start)} to ${shortDay(DEMO_IMPACT.pilot.end)}`,
};
