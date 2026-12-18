/** Offline sample for the report schedules screens (no API configured). Synthetic; the build step of the real packs is the server's. */
import { formatMetric } from "../metric-source/format";
import { whenText } from "./logic";
import type {
  Channel, DefaultSub, LinkInfo, NewDefault, NewSubscription, PackCell, PackDoc, PackInfo, PackKey, PackRow, PackSection, Schedules, Send,
  SubStatus, Subscription,
} from "./types";

const PACKS: PackInfo[] = [
  { key: "line_owner_weekly", title: "Line owner weekly", audience: "People who own a line", cadence: "weekly", allowed: true, why: null,
    description: "Your lines: KPIs against goals, biggest losses, stops left without a reason, projects at risk.", default_weekday: 0, default_month_day: 1, default_time: "07:00" },
  { key: "department_weekly", title: "Department weekly", audience: "A department's lead and manager", cadence: "weekly", allowed: true, why: null,
    description: "Your department's goals, request queue health and projects at risk.", default_weekday: 0, default_month_day: 1, default_time: "07:00" },
  { key: "plant_monthly", title: "Plant monthly", audience: "Plant leadership", cadence: "monthly", allowed: true, why: null,
    description: "Departments side by side, cost of downtime and verified wins.", default_weekday: 0, default_month_day: 1, default_time: "07:00" },
  { key: "pilot_weekly", title: "Pilot weekly", audience: "Whoever runs a pilot plant", cadence: "weekly", allowed: true, why: null,
    description: "Pilot-ready checklist per line and the first verified wins.", default_weekday: 0, default_month_day: 1, default_time: "07:00" },
];
const info = (k: PackKey) => PACKS.find((p) => p.key === k)!;

let n = 0;
const id = (p: string) => `${p}-${++n}`;
const state: { subs: Subscription[]; sends: Send[]; defaults: DefaultSub[] } = {
  subs: [], defaults: [],
  sends: [
    { id: "send-1", user_id: "me", pack_key: "line_owner_weekly", channel: "email", period_key: "2026-W51", status: "sent", attempts: 1, error: null,
      subject: "Line owner weekly: Dec 7 to Dec 13", size_bytes: 41200, scheduled_for: "2026-12-14T07:00:00Z", sent_at: "2026-12-14T07:00:04Z" },
    { id: "send-2", user_id: "me", pack_key: "line_owner_weekly", channel: "teams", period_key: "2026-W51", status: "failed", attempts: 2, error: "teams: HTTP 500",
      subject: "Line owner weekly: Dec 7 to Dec 13", size_bytes: 2100, scheduled_for: "2026-12-14T07:00:00Z", sent_at: null },
  ],
};

const wait = <T>(v: T): Promise<T> => new Promise((r) => setTimeout(() => r(structuredClone(v)), 60));

export const sampleSchedules = (): Promise<Schedules> => wait({
  packs: PACKS, subscriptions: state.subs, channels: { email: true, teams: false, slack: false }, tz: "America/Chicago", is_admin: true,
  departments: ["production", "maintenance", "quality", "controls", "process_engineering", "continuous_improvement", "npi", "plant_leadership"],
});

export function sampleSubscribe(b: NewSubscription): Promise<Subscription> {
  const p = info(b.pack_key);
  const fields = { weekday: p.cadence === "monthly" ? null : b.weekday ?? 0, month_day: p.cadence === "monthly" ? b.month_day ?? 1 : null, time: b.time, tz: b.tz };
  const next = { ...fields, next_text: whenText(p, fields) };
  const old = state.subs.find((s) => s.pack_key === b.pack_key && s.channel === b.channel);
  if (old) { Object.assign(old, next, { status: "active" }); return wait(old); }
  const s: Subscription = { id: id("sub"), pack_key: b.pack_key, channel: b.channel, status: "active", source: "self", ...next };
  state.subs.push(s);
  return wait(s);
}

export function sampleStatus(subId: string, status: SubStatus): Promise<Subscription> {
  const s = state.subs.find((x) => x.id === subId)!;
  s.status = status;
  return wait(s);
}

export const sampleSends = (): Promise<Send[]> => wait([...state.sends].reverse());
export function sampleRetry(sendId: string): Promise<Send> {
  const s = state.sends.find((x) => x.id === sendId)!;
  Object.assign(s, { status: "sent", error: null, attempts: s.attempts + 1, sent_at: "2026-12-17T09:00:00Z" });
  return wait(s);
}

export const sampleDefaults = (): Promise<DefaultSub[]> => wait(state.defaults);
export function sampleSetDefault(b: NewDefault): Promise<DefaultSub> {
  const p = info(b.pack_key);
  const d: DefaultSub = { id: id("def"), role_key: b.role_key, pack_key: b.pack_key, channel: b.channel, weekday: p.cadence === "monthly" ? null : b.weekday ?? 0,
    month_day: p.cadence === "monthly" ? b.month_day ?? 1 : null, time: b.time };
  state.defaults = [...state.defaults.filter((x) => !(x.role_key === d.role_key && x.pack_key === d.pack_key && x.channel === d.channel)), d];
  return wait(d);
}
export function sampleDeleteDefault(defId: string): Promise<null> {
  state.defaults = state.defaults.filter((d) => d.id !== defId);
  return wait(null);
}

export const sampleLink = (token: string): Promise<LinkInfo> => {
  if (token === "bad") return Promise.reject(new Error("invalid"));
  return wait({ action: token.startsWith("pause") ? "pause" : "unsubscribe", pack_title: "Line owner weekly", channel: "email" as Channel, done: false });
};

// ---- a sample pack, built the way the server builds one (figures carry the raw value and unit) ---------------------------

function cell(label: string, value: number | null, unit: string, extra: Partial<PackCell> = {}): PackCell {
  const goal = extra.goal ?? null;
  return { label, kpi: extra.kpi ?? null, value, unit, display: formatMetric(value, unit), status: value == null ? "no_data" : "live", goal,
    goal_display: goal == null ? null : formatMetric(goal, unit), ...extra };
}
const row = (label: string, cells: PackCell[] = [], extra: Partial<PackRow> = {}): PackRow => ({ label, cells, ...extra });
const section = (key: string, title: string, rows: PackRow[], empty: string, cells: PackCell[] = []): PackSection =>
  ({ key, title, note: null, cells, rows, more: 0, empty });

export function samplePack(key: PackKey): Promise<PackDoc> {
  const p = info(key);
  const weekly = p.cadence === "weekly";
  const sections: PackSection[] = {
    line_owner_weekly: [
      section("kpis", "KPIs against goals", [
        row("Filler 1", [cell("OEE", 70.6, "%", { kpi: "oee", goal: 85 }), cell("Downtime this week", 412.4, "min", { kpi: "downtime_minutes" })], { line_id: "line-1", href: "/lines/line-1" }),
        row("Packaging 2", [cell("OEE", 78.2, "%", { kpi: "oee", goal: 85 }), cell("Downtime this week", 190, "min", { kpi: "downtime_minutes" })], { line_id: "line-2", href: "/lines/line-2" }),
      ], "You own no line yet."),
      section("losses", "Biggest loss per line", [row("Filler 1", [cell("Capper jam", 88, "min")], { line_id: "line-1" }), row("Packaging 2", [cell("Label feed", 41, "min")], { line_id: "line-2" })], "No stops this week."),
      section("untagged", "Stops left without a reason", [row("Filler 1", [cell("Stops waiting for a reason", 6, "stops")], { line_id: "line-1" })], "Every stop has a reason."),
      section("projects", "Projects at risk", [row("Capper guard redesign", [], { line_id: "line-1", detail: "Filler 1: Past its date", href: "/projects/p1" })], "No project is at risk.", [cell("Overdue tickets on your lines", 2, "")]),
    ],
    department_weekly: [
      section("goals", "Production goals", [row("Cut unplanned downtime 10%", [cell("Now", 412, "min", { kpi: "downtime_minutes", goal: 360 })], { detail: "at risk" })], "No goal is set for this period."),
      section("queue", "Request queue health", [], "No requests this week.", [cell("Opened", 9, ""), cell("Closed", 7, ""), cell("Open now", 5, ""), cell("Past their due date", 1, "")]),
      section("projects", "Projects at risk", [row("Capper guard redesign", [], { line_id: "line-1", detail: "Filler 1: Past its date" })], "No project is at risk."),
    ],
    plant_monthly: [
      section("plant", "Akron", [], "No plant figures yet.", [cell("OEE", 74.4, "%", { kpi: "oee" }), cell("Downtime", 3120, "min", { kpi: "downtime_minutes" })]),
      section("departments", "Departments side by side", [
        row("Production", [cell("OEE", 74.4, "%", { kpi: "oee" }), cell("Opened", 31, "")]), row("Maintenance", [cell("Opened", 52, ""), cell("Closed", 49, "")]),
      ], "No department has figures yet."),
      section("cost", "Cost of downtime", [], "", [cell("Cost of downtime", null, "cost", { kpi: "cost_of_downtime", note: "Set the plant's downtime cost per hour to see this." })]),
      section("wins", "Verified wins", [row("Capper jam fix", [cell("Recovered per day", 42, "min")], { line_id: "line-1", detail: "Filler 1, finished 2026-11-18" })], "No verified win this month."),
    ],
    pilot_weekly: [
      section("checklist", "Pilot-ready checklist", [
        row("Filler 1", [cell("Checklist passed", 4, ""), cell("of", 6, "")], { line_id: "line-1", detail: "in progress, 9 days since first data" }),
        row("Filler 1: At least 14 days of stops", [], { line_id: "line-1", detail: "9 days of stops. Import 5 more days of stops." }),
      ], "No pilot line yet."),
      section("wins", "First wins", [row("Capper jam fixed", [], { line_id: "line-1", detail: "Filler 1, confirmed 2026-12-18" })], "No verified win yet."),
    ],
  }[key];
  return wait({
    key, title: p.title, cadence: p.cadence, recipient: { user_id: "me", name: "You", department: "Production" }, sections, as_of: "2026-12-21T07:00:00Z",
    period: weekly ? { key: "2026-W51", label: "Dec 14 to Dec 20", start: "2026-12-14", end: "2026-12-20" } : { key: "2026-11", label: "November 2026", start: "2026-11-01", end: "2026-11-30" },
    footer: "Built for you from what you can open in Racklore. Facts for discussion; nothing here approves a part or a change.",
  });
}
