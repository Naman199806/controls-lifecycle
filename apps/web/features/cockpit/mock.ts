/** Offline stand-in for the cockpit API (no API configured): the demo line "Filler line 1" has a week of data, any
 *  other line is empty so each card shows what to connect. Mirrors the server's fixed ranking only so the screen
 *  can be seen; on the real app `rules.today` decides. */
import type { Cockpit, CockpitDigest } from "./types";

export const DEMO_LINE = "line-a1";
const NOW = "2026-12-08T09:00:00Z";
const day = (n: number) => new Date(Date.parse(NOW) + n * 86_400_000).toISOString();
const dueDay = (n: number) => day(n).slice(0, 10);

const EMPTY_KPI = "Upload a MES production and downtime export (Line > KPIs & losses) to see OEE and the biggest losses.";
const RULE = {
  incident: "Open incidents come first; a lower severity number (worse) scores higher.",
  review: "A change waiting for your review scores higher when it touches safety and the longer it waits.",
  part: "A discontinued or end-of-life installed part with no spare is a risk; it scores below any change waiting for you, and higher on a critical machine.",
  pm: "A preventive task due or overdue; the more days overdue, the higher.",
  milestone: "A project milestone due or overdue; the more days overdue, the higher.",
  meeting: "An open action from the last daily meeting; overdue ones score higher.",
};
const TARGET_SOURCE = "Racklore default (85% OEE). Set your own target in line settings when your plant has one; the rule is fixed: green at target, amber within 10 points, red below.";
const HEALTH_RULE = "Green at or above the target; amber within 10 points below it; red further below. Fixed thresholds, not a forecast.";

export function mockCockpit(lineId: string): Cockpit {
  if (lineId !== DEMO_LINE) return emptyCockpit(lineId);
  return {
    line_id: lineId, line: "Filler line 1", plant: "Akron Assembly", as_of: NOW,
    health: {
      state: "amber", label: "Below target", rule: HEALTH_RULE, target: 0.85, target_source: TARGET_SOURCE,
      today: { oee: 0.762, availability: 0.88, performance: 0.91, quality: 0.952 },
      week: { oee: 0.781, availability: 0.9, performance: 0.915, quality: 0.948 },
      previous_week: { oee: 0.806, availability: 0.92, performance: 0.92, quality: 0.952 },
      trend: "down", oee_points_change: -2.5, has_data: true, empty: null,
      source: "ISO 22400-2:2014 and Nakajima, Introduction to TPM (1988). Planned downtime is excluded from availability.",
    },
    losses: {
      cost_per_hour: 12000, cost_source: "Plant controller, 2026 budget", empty: null,
      rows: [
        { key: "m1|E-101", label: "Filler valve jam", minutes: 270, dollars: 54000, machine_id: "mach-filler", machine_name: "Filler PLC cell",
          machine_href: "/machines/mach-filler", history_href: "/machines/mach-filler/history" },
        { key: "m2|S-02", label: "Cap press starved", minutes: 95, dollars: 19000, machine_id: "mach-press", machine_name: "Cap press",
          machine_href: "/machines/mach-press", history_href: "/machines/mach-press/history" },
        { key: "m3|C-14", label: "Palletizing robot fault", minutes: 40, dollars: 8000, machine_id: "mach-robot", machine_name: "Palletizing robot",
          machine_href: "/machines/mach-robot", history_href: "/machines/mach-robot/history" },
      ],
    },
    do_today: {
      method_version: "today-2026-12a", total: 7, hidden: 0, notes: [], empty: null,
      items: [
        { rank: 1, kind: "incident", ref: "i1", title: "Filler stopped: E-101", href: "/incidents/i1", machine: "Filler PLC cell", score: 130,
          why: "Open incident on Filler PLC cell, severity 1, open 0 days.", rule: RULE.incident, due_on: null, evidence: ["incident:i1"] },
        { rank: 2, kind: "incident", ref: "i2", title: "Capper cap jam", href: "/incidents/i2", machine: "Cap press", score: 106,
          why: "Open incident on Cap press, severity 3, open 1 day.", rule: RULE.incident, due_on: null, evidence: ["incident:i2"] },
        { rank: 3, kind: "review_waiting", ref: "cr1", title: "E-101 troubleshooting guide", href: `/lines/${lineId}/hub/changes/cr1`, machine: null, score: 82,
          why: "Change waiting for your review, 2 days.", rule: RULE.review, due_on: null, evidence: ["change_request:cr1"] },
        { rank: 4, kind: "obsolete_no_spare", ref: "d1", title: "1756-ENBT (Ethernet bridge)", href: "/machines/mach-filler/parts", machine: "Filler PLC cell", score: 78,
          why: "Installed part on Filler PLC cell is discontinued and has no spare on the shelf.", rule: RULE.part, due_on: null, evidence: ["device:d1"] },
        { rank: 5, kind: "pm_due", ref: "p1", title: "Lubricate chain", href: "/machines/mach-press/pm", machine: "Cap press", score: 70,
          why: "PM on Cap press: 10 days overdue.", rule: RULE.pm, due_on: dueDay(-10), evidence: ["pm_task:p1"] },
        { rank: 6, kind: "milestone_due", ref: "ms1", title: "Filler fixture retrofit: order parts", href: `/lines/${lineId}/projects`, machine: null, score: 52,
          why: "Milestone 2 days overdue.", rule: RULE.milestone, due_on: dueDay(-2), evidence: ["milestone:ms1"] },
        { rank: 7, kind: "meeting_action", ref: "a1", title: "Replace guard switch", href: `/lines/${lineId}/meeting`, machine: null, score: 40,
          why: "Action from the last daily meeting, due tomorrow, owner Dana.", rule: RULE.meeting, due_on: dueDay(1), evidence: ["meeting_action:a1"] },
      ],
    },
    projects: {
      empty: null,
      rows: [
        { id: "pj1", title: "Filler fixture retrofit", status: "in progress", due_on: dueDay(30), owner: "Dana", href: `/lines/${lineId}/projects` },
        { id: "pj2", title: "Replace Ethernet bridges", status: "planned", due_on: dueDay(75), owner: "Erin", href: `/lines/${lineId}/projects` },
      ],
    },
    changed: {
      since: day(-7), empty_main: null, empty_plc: null, empty_parameters: null,
      main: [{ kind: "main", id: "c1", when: day(-2), title: "Capper jam E21 guide", detail: "Approved by Ben Okafor", machine: null, href: `/lines/${lineId}/hub/changes/c1` }],
      plc: [{ kind: "plc", id: "pl1", when: day(-3), title: "Filler PLC cell: new PLC program version (filler_v14.L5X)", detail: "3 rungs changed", machine: "Filler PLC cell", href: "/machines/mach-filler/changes" }],
      parameters: [{ kind: "parameter", id: "pe1", when: day(-1), title: "Filler PLC cell: Fill temperature above limit", detail: "Out of spec", machine: "Filler PLC cell", href: "/machines/mach-filler/process" }],
    },
  };
}

function emptyCockpit(lineId: string): Cockpit {
  return {
    line_id: lineId, line: "This line", plant: "", as_of: NOW,
    health: {
      state: "unknown", label: "No OEE data", rule: HEALTH_RULE, target: 0.85, target_source: TARGET_SOURCE,
      today: { oee: null, availability: null, performance: null, quality: null },
      week: { oee: null, availability: null, performance: null, quality: null },
      previous_week: { oee: null, availability: null, performance: null, quality: null },
      trend: "unknown", oee_points_change: null, has_data: false, empty: EMPTY_KPI, source: "",
    },
    losses: { rows: [], cost_per_hour: 25000, cost_source: "Racklore default for a high-volume line. Replace it with your plant's own figure.", empty: EMPTY_KPI },
    do_today: { items: [], total: 0, hidden: 0, method_version: "today-2026-12a", notes: [], empty: "Nothing needs you today. Incidents, reviews, PMs, parts and meeting actions appear here as they come in." },
    projects: null,
    changed: {
      since: day(-7), main: [], plc: [], parameters: [],
      empty_main: "Nothing was merged into line main this week.",
      empty_plc: "Upload a PLC project for a machine (or connect the collector) to see program changes.",
      empty_parameters: "Import process parameters for a machine to see drift and out-of-spec events.",
    },
  };
}

export function mockDigest(lineId: string): CockpitDigest {
  const c = mockCockpit(lineId);
  const link = `https://app.racklore.example/lines/${lineId}`;
  const lines = [`${c.line} on 2026-12-08`, "OEE 78.1% against a target of 85% (amber).", "Do today:",
    ...c.do_today.items.map((i) => `${i.rank}. ${i.title}. ${i.why}`), link];
  return { subject: `${c.line}: OEE 78.1%, amber. ${c.do_today.items.length} things to do today`, text: lines.join("\n") + "\n", link, as_of: NOW };
}
