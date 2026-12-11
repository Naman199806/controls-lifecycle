/** Offline stand-in for the focus API (no API configured): the demo company is in a pilot on "Filler line 1". In the
 *  demo, focus starts off so the whole product (and each persona's sidebar) shows; Settings > Pilot focus turns it
 *  on, remembered in this browser. Numbers are fixed sample values computed the server's way (see routes/focus.py). */
import { DEMO_IMPACT } from "../impact/demo";
import { DEMO_LOSS_WINDOW, DEMO_LOSS_WINDOW_TEXT, DEMO_LOSSES, DEMO_PILOT_WINDOWS, demoOpenStops } from "../../lib/mock/demo-line";
import { FIX_FIRST_RULE } from "./fix-first";
import type { FocusHome, FocusNumber, FocusSetting } from "./types";

export const DEMO_FOCUS_LINE = "line-a1";

const WHY = "Pilot focus keeps the menu to the one problem the pilot is measured on: stops on this line get fixed faster and "
  + "come back less. Home shows the number, Stops is where a tech works a stop, Line main holds what the line knows, "
  + "Results is the pilot against its baseline, Review is what waits for a person. Everything else is under More and "
  + "every page still opens by its link. An owner or admin can turn focus off here for the whole company.";

const KEY = "rl.demo.focus";

function stored(): boolean | null {
  try {
    const v = typeof window === "undefined" ? null : window.localStorage.getItem(KEY);
    return v === "on" ? true : v === "off" ? false : null;
  } catch { return null; }
}

let choice: boolean | null = stored();

export function mockFocus(): FocusSetting {
  return {
    enabled: choice ?? false, source: "admin",
    pilot_line_id: DEMO_FOCUS_LINE, pilot_line_name: "Filler line 1",
    updated_by: null, updated_at: choice == null ? null : new Date().toISOString(), can_edit: true, why: WHY,
  };
}

export function setMockFocus(enabled: boolean | null): FocusSetting {
  choice = enabled;
  try {
    if (typeof window !== "undefined") {
      if (enabled == null) window.localStorage.removeItem(KEY); else window.localStorage.setItem(KEY, enabled ? "on" : "off");
    }
  } catch { /* storage unavailable: the choice lasts until reload */ }
  return mockFocus();
}

const METHOD = "A stop is a corrective work order (or one with a failure code) on a machine of this line, from the plant's CMMS. "
  + "Downtime minutes: the sum of the stops' recorded downtime. MTTR: mean minutes from a stop's work order opening to closing "
  + "(closed stops only). Repeat stop: a stop with the same fault on the same machine as one in the 14 days before it "
  + "(rules.repeat_faults). The key numbers compare the pilot with the 30 days before it (rules.impact, the windows named "
  + "on the page); the biggest loss is over the last 7 days.";

export function mockFocusHome(lineId: string): FocusHome {
  const demo = lineId === DEMO_FOCUS_LINE;
  const w = DEMO_PILOT_WINDOWS;
  // Brief 167: the three key numbers are the pilot against its baseline by `rules.impact` (the same windows and
  // figures Results shows); the open stops and the biggest loss are the lists the Work page and Home read.
  const num = (key: FocusNumber["key"], label: string, unit: string, now: number, before: number): FocusNumber =>
    ({ key, label, unit, this_week: now, baseline_week: before, change: Math.round((now - before) * 10) / 10, better: now < before ? true : now > before ? false : null });
  return {
    line_id: lineId, line_name: demo ? "Filler line 1" : "Line", as_of: "2026-12-09",
    week: demo ? { since: w.pilot.since, until: w.pilot.until, days: w.pilot.days, label: `The pilot, ${w.pilot_text}`, stops: w.pilot.stops }
      : { since: "2026-12-03", until: "2026-12-09", days: 7, label: "Last 7 days", stops: 0 },
    baseline: demo ? { since: w.baseline.since, until: w.baseline.until, days: w.baseline.days, label: `The 30 days before the pilot, ${w.baseline_text}`, stops: w.baseline.stops }
      : { since: "2026-10-03", until: "2026-11-01", days: 30, label: "30 days before the pilot started on 2026-11-02", stops: 0 },
    numbers: demo ? [
      num("downtime_minutes", "Downtime in the pilot", "minutes", DEMO_IMPACT.pilot.downtime_minutes, DEMO_IMPACT.baseline.downtime_minutes),
      num("mttr_minutes", "Mean time to repair", "minutes", DEMO_IMPACT.pilot.mttr_minutes ?? 0, DEMO_IMPACT.baseline.mttr_minutes ?? 0),
      num("repeat_stops", "Repeat stops", "stops", DEMO_IMPACT.pilot.repeat_stops, DEMO_IMPACT.baseline.repeat_stops),
    ] : [
      { key: "downtime_minutes", label: "Downtime this week", unit: "minutes", this_week: 0, baseline_week: 0, change: 0, better: null },
      { key: "mttr_minutes", label: "Mean time to repair", unit: "minutes", this_week: null, baseline_week: null, change: null, better: null },
      { key: "repeat_stops", label: "Repeat stops", unit: "stops", this_week: 0, baseline_week: 0, change: 0, better: null },
    ],
    open_stops: demo ? demoOpenStops() : [],
    loss_window: demo ? { since: DEMO_LOSS_WINDOW.since, until: DEMO_LOSS_WINDOW.until, days: DEMO_LOSS_WINDOW.days, label: `Last ${DEMO_LOSS_WINDOW.days} days, ${DEMO_LOSS_WINDOW_TEXT}`, stops: 0 } : undefined,
    fix_first: demo ? DEMO_LOSSES.map((l) => ({
      machine_id: l.machine_id, machine: l.machine, fault: l.fault, basis: "failure_code", stops: l.stops, downtime_minutes: l.minutes, last_stop: l.last_stop, evidence: [],
    })) : [],
    notes: demo ? [] : ["No stops in the baseline window: import the CMMS work orders from before the pilot to compare."],
    method: METHOD,
    fix_first_rule: FIX_FIRST_RULE,
  };
}
