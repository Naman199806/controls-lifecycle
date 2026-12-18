/** Offline demo for My wins (no API configured). Sample numbers for the current week; every other week is quiet. */
import { weekKey, weekStart } from "./logic";
import type { Wins } from "./types";

const EXPLAIN = "Minutes per month the line no longer stops, measured by the project's own before and after downtime check (stops on the same machines and faults, same length of time). Counted only for projects you led and marked done this week.";

export function mockWins(week?: string): Wins {
  const now = weekKey(new Date());
  const key = week ?? now;
  const start = weekStart(key);
  const end = new Date(start.getTime() + 6 * 86_400_000);
  const day = (d: Date) => d.toISOString().slice(0, 10);
  const base = { week: key, start: day(start), end: day(end), explain: EXPLAIN, personal: true };
  if (key !== now) {
    return { ...base, items: [
      { key: "tickets", label: "Tickets closed", count: 0, href: "/my-work" }, { key: "pm", label: "PM jobs closed", count: 0, href: "/my-work" },
      { key: "rounds", label: "Rounds done", count: 0, href: null }, { key: "fixes", label: "Fixes confirmed", count: 0, href: null },
    ], recovered_minutes_per_month: null, recovered_projects: [], sentence: "Nothing closed yet this week. A quiet week is still a week." };
  }
  return { ...base, items: [
    { key: "tickets", label: "Tickets closed", count: 3, href: "/my-work" }, { key: "pm", label: "PM jobs closed", count: 2, href: "/my-work" },
    { key: "rounds", label: "Rounds done", count: 4, href: null }, { key: "fixes", label: "Fixes confirmed", count: 1, href: null },
  ], recovered_minutes_per_month: 120, recovered_projects: [{ title: "Stop the Filler 2 label jam", href: "/projects", minutes_per_month: 120 }],
  sentence: "This week you closed: 3 tickets closed, 2 pm jobs closed, 4 rounds done, 1 fixes confirmed, 120 minutes a month of downtime recovered." };
}
