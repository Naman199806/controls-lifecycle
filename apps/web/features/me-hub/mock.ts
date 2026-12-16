/** Offline sample for the Me overview: the demo plant, as its plant manager. Used only when no API is configured. */
import type { Summary } from "./api";

const row = (key: string, label: string, count: number, href: string) => ({ key, label, count, href });
const kpi = (key: string, name: string, unit: string, value: number | null, target: number | null, goal_status: string | null) =>
  ({ key, name, unit, value, target, goal_status, status: value === null ? ("no_data" as const) : ("live" as const),
    feed_hint: value === null ? "Connect stop data to see this." : "" });

export const mockSummary = (): Summary => ({
  department_key: "plant_leadership",
  today: [
    row("approvals", "Line book changes waiting on me", 2, "/book"),
    row("goals", "Goals waiting for my answer", 1, "/me?tab=scorecard"),
    row("tickets", "Tickets due", 3, "/tickets"),
    row("stops", "Stops to tag on my lines", 4, "/floor/stops"),
    row("pm", "PMs due", 1, "/me?tab=work"),
    row("rounds", "Rounds due", 0, "/floor/rounds"),
  ],
  kpis: [
    kpi("oee", "OEE", "%", 58, 65, "at_risk"),
    kpi("mttr", "Mean time to repair", "min", 46, 40, "on_track"),
    kpi("scrap_pct", "Scrap", "%", 2.4, null, null),
    kpi("schedule_attainment", "Schedule attainment", "%", null, null, null),
  ],
  wins: { off: false, items: [{ title: "Capper jam fix", href: "/projects/pr-capper", on: "2026-11-02", minutes_per_month: 120 }] },
  one_on_one: { manager: "Dana Cole", notes: "Talk about the capper and the PM backlog.", last_met_at: "2026-12-02T15:00:00Z" },
  setup: [{ key: "numbers", label: "See your numbers" }],
  skills: [{ title: "Capper changeover", line: "Line A1", on: "2026-09-14" }],
  development_goals: [{ title: "Development: lead one kaizen", status: "on_track" }],
});
