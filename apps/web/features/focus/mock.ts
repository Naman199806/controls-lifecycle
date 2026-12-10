/** Offline stand-in for the focus API (no API configured): the demo company is in a pilot on "Filler line 1". In the
 *  demo, focus starts off so the whole product (and each persona's sidebar) shows; Settings > Pilot focus turns it
 *  on, remembered in this browser. Numbers are fixed sample values computed the server's way (see routes/focus.py). */
import type { FocusHome, FocusSetting } from "./types";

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
  + "(rules.repeat_faults). This week is the last 7 days; the baseline week is the 30 days before the pilot started (or before "
  + "this week when there is no pilot), scaled to 7 days. MTTR is an average, so it is not scaled.";

export function mockFocusHome(lineId: string): FocusHome {
  const demo = lineId === DEMO_FOCUS_LINE;
  return {
    line_id: lineId, line_name: demo ? "Filler line 1" : "Line", as_of: "2026-12-09",
    week: { since: "2026-12-03", until: "2026-12-09", days: 7, label: "Last 7 days", stops: demo ? 6 : 0 },
    baseline: { since: "2026-10-03", until: "2026-11-01", days: 30, label: "30 days before the pilot started on 2026-11-02", stops: demo ? 41 : 0 },
    numbers: demo ? [
      { key: "downtime_minutes", label: "Downtime this week", unit: "minutes", this_week: 212, baseline_week: 386.4, change: -174.4, better: true },
      { key: "mttr_minutes", label: "Mean time to repair", unit: "minutes", this_week: 31.5, baseline_week: 52.8, change: -21.3, better: true },
      { key: "repeat_stops", label: "Repeat stops", unit: "stops", this_week: 2, baseline_week: 3.5, change: -1.5, better: true },
    ] : [
      { key: "downtime_minutes", label: "Downtime this week", unit: "minutes", this_week: 0, baseline_week: 0, change: 0, better: null },
      { key: "mttr_minutes", label: "Mean time to repair", unit: "minutes", this_week: null, baseline_week: null, change: null, better: null },
      { key: "repeat_stops", label: "Repeat stops", unit: "stops", this_week: 0, baseline_week: 0, change: 0, better: null },
    ],
    open_stops: demo ? [
      { id: "inc-demo-open", title: "Filler PLC cell faulted: infeed jam", severity: 1, status: "open", started_at: "2026-12-09T06:42:00Z",
        machine_id: "mach-filler", machine: "Filler PLC cell", fault_code: "E-101" },
      { id: "inc-demo-press", title: "Cap press starved: no caps at chute", severity: 2, status: "monitoring", started_at: "2026-12-09T09:15:00Z",
        machine_id: "mach-press", machine: "Cap press", fault_code: "S-02" },
    ] : [],
    fix_first: demo ? [
      { machine_id: "mach-filler", machine: "Filler PLC cell", fault: "E-101", basis: "failure_code", stops: 7, downtime_minutes: 270, last_stop: "2026-12-09",
        evidence: ["work_order:WO-8812", "work_order:WO-8830"] },
      { machine_id: "mach-press", machine: "Cap press", fault: "S-02", basis: "failure_code", stops: 4, downtime_minutes: 95, last_stop: "2026-12-07",
        evidence: ["work_order:WO-8790"] },
      { machine_id: "mach-robot", machine: "Palletizing robot", fault: "SRVO-062", basis: "fault_code_in_text", stops: 2, downtime_minutes: 40, last_stop: "2026-12-02",
        evidence: ["work_order:WO-8741"] },
    ] : [],
    notes: demo ? [] : ["No stops in the baseline window: import the CMMS work orders from before the pilot to compare."],
    method: METHOD,
    fix_first_rule: "Faults on this line in the last 30 days, grouped as the same fault on the same machine (rules.repeat_faults), ranked by downtime minutes, then by number of stops.",
  };
}
