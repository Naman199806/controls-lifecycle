/** Offline SAMPLE for /my-lines (brief 233). Not from a real plant. `localStorage["rl:my-lines-sample"]` = 0, 1 or 3. */
import type { LineCardData, MyLine, MyLines } from "./types";

const owner = { user_id: "u-casey", name: "Casey Lund", department: "Production" };
const none = { count: 0, items: [] };
const noTrust = { status: "not_enough_data" as const, label: "Not enough data", reasons: ["No live connection is turned on for this line."], gaps: [], minutes_affected: 0 };

const CARDS: LineCardData[] = [
  {
    line_id: "line-a1", name: "Filler line 1", plant_id: "plant-akron", plant_name: "Akron", owner, has_data: true, connect: null,
    downtime: { today: 96, week: 240, normal_day: 45, week_normal: 135, today_over: true, week_over: true, source: "stop_log" },
    oee: { value: 61.4, goal: 75, below: true },
    biggest_loss: { label: "Jam at infeed", machine_id: "mach-filler", machine_name: "Filler PLC cell", minutes: 130 },
    stops_waiting: 4,
    overdue_tickets: { count: 1, items: [{ id: "t-1", title: "#1042 Replace guard switch", detail: "Due 2026-12-11", href: "/tickets" }] },
    projects_at_risk: { count: 1, items: [{ id: "prj-guard", title: "Guard door fixture", detail: "Overdue since 2026-12-09", href: "/projects/prj-guard" }] },
    changes_waiting: { count: 1, items: [{ id: "c-1", title: "BC-12 New cap torque", detail: "Waiting on you", href: "/book" }] },
    trust: { status: "trusted", label: "Trusted", reasons: [], gaps: [], minutes_affected: 0 },
    machine_id: "mach-filler", score: 23,
    why: ["1 line book change waiting on you", "1 overdue ticket", "1 project at risk", "downtime over normal", "OEE under goal", "4 stops waiting for a reason"],
  },
  {
    line_id: "line-a2", name: "Packaging line 2", plant_id: "plant-akron", plant_name: "Akron", owner, has_data: true, connect: null,
    downtime: { today: 12, week: 70, normal_day: 30, week_normal: 90, today_over: false, week_over: false, source: "stop_log" },
    oee: { value: 78.2, goal: 75, below: false },
    biggest_loss: { label: "Label roll empty", machine_id: "mach-wrap", machine_name: "Case wrapper", minutes: 28 },
    stops_waiting: 2, overdue_tickets: none, projects_at_risk: none, changes_waiting: none, trust: noTrust,
    machine_id: "mach-wrap", score: 2, why: ["2 stops waiting for a reason"],
  },
  {
    line_id: "line-a3", name: "Machining cell", plant_id: "plant-akron", plant_name: "Akron", owner, has_data: false,
    connect: { message: "Connect this line's data: a live connection or a MES production and downtime export.", href: "/lines/line-a3/data" },
    downtime: null, oee: null, biggest_loss: null, stops_waiting: 0, overdue_tickets: none, projects_at_risk: none, changes_waiting: none,
    trust: noTrust, machine_id: "mach-cnc", score: 0, why: [],
  },
];

let weekly = false;
const RULE = "Needs me most = points, highest first; equal points go by line name. 5 points for each line book change waiting on you, 3 for each overdue ticket and each project at risk, 4 when downtime today or this week is more than 20% and 10 minutes over normal, 4 when OEE is under goal, 1 for each stop waiting for a reason (at most 10), 2 when the data says check this.";
const NORMAL_RULE = "Normal is the average unplanned downtime a day over the 28 days before this week, counting only days with data (at least 5). Days are UTC.";

export function sample(count: number): MyLines {
  return { lines: CARDS.slice(0, count), rule: RULE, normal_rule: NORMAL_RULE, weekly_summary: weekly, as_of: "2026-12-16T14:00:00Z" };
}

export function mockLines(): MyLines {
  const set = typeof window === "undefined" ? null : window.localStorage.getItem("rl:my-lines-sample");
  return sample(set === "0" ? 0 : set === "1" ? 1 : 3);
}

export function mockLine(id: string): MyLine {
  const card = CARDS.find((c) => c.line_id === id);
  if (!card) throw new Error("Line not found");
  return {
    card, normal_rule: NORMAL_RULE,
    people: [
      { user_id: "u-casey", name: "Casey Lund", title: "Line lead", department: "Production", tie: "owner" },
      { user_id: "u-alex", name: "Alex Gray", title: "Operator", department: "Production", tie: "solid" },
      { user_id: "u-rowan", name: "Rowan Ives", title: "Process engineer", department: "Process engineering", tie: "dotted" },
    ],
    handover: { report: { id: "r-1", shift_name: "Day", shift_day: "2026-12-16", lead_notes: "Watch the infeed guide; it was reset twice.", signed_name: "Alex Gray" }, notes: [] },
    wins: id === "line-a1" ? [{ id: "prj-servo", title: "Servo capper retrofit", href: "/projects/prj-servo", minutes_per_day: 12 }] : [],
    week: { changeovers: 3, rounds_late: 1, rounds_skipped: 0 },
  };
}

export function mockWeekly(on: boolean): boolean {
  weekly = on;
  return weekly;
}
