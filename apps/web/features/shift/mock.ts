/** Synthetic shift data for mock mode (no API configured): one filler line, shift A of Dec 8 2026, a jam, a
 *  handover note and a few meeting actions. Kept in memory for the session. Every number here is made up. */
import { sampleNotRead } from "../parts-read/sample";
import type {
  MeetingAction, MeetingBoard, NewMeetingAction, ReportEdit, Section, ShiftOverview, ShiftReport, Tile,
} from "./types";

const SRC = "SQDC tiered daily management board: fixed thresholds set by the line; ISO 22400-2:2014 KPIs.";

const TILES: Tile[] = [
  { key: "safety", label: "Safety", status: "green", value: 0, unit: "events", display: "0", reasons: [],
    rule: "Red when more than 0 safety events are reported", source: SRC },
  { key: "quality", label: "Quality", status: "red", value: 0.011, unit: "scrap rate", display: "1.1%",
    reasons: ["1 process values out of spec, limit 0"],
    rule: "Red when scrap is above 2.0% or more than 0 out-of-spec events", source: SRC },
  { key: "delivery", label: "Delivery", status: "red", value: 0.9, unit: "of plan", display: "90.0%",
    reasons: ["90.0% of plan (3600 of 4000), target 95.0%"], rule: "Red when output is below 95.0% of plan", source: SRC },
  { key: "cost", label: "Cost", status: "green", value: 40, unit: "min unplanned", display: "40 min", reasons: [],
    rule: "Red when unplanned downtime is above 45 min per shift", source: SRC },
];

const FACTS: [string, string, [string, string, string | null][]][] = [
  ["output", "Output vs plan", [["output", "Output 3600 good units of 4000 planned (90.0%)", null]]],
  ["oee", "OEE and top losses", [
    ["oee", "OEE 71.2%: availability 87.5%, performance 85.7%, quality 98.9%", null],
    ["downtime", "Unplanned downtime 40 min in 3 stops; planned stops 30 min", null],
    ["loss-1", "Top loss 1: Filler 1, Bottle jam, 30 min in 2 stops", "/machines/m-filler"],
    ["loss-2", "Top loss 2: Labeller 1, Label web break, 10 min in 1 stops", "/machines/m-labeller"]]],
  ["stops", "Stops", [
    ["stop-1", "07:10 Filler 1: Bottle jam, 22 min", "/machines/m-filler"],
    ["stop-2", "10:05 Labeller 1: Label web break, 10 min", "/machines/m-labeller"],
    ["stop-3", "12:40 Filler 1: Bottle jam, 8 min", "/machines/m-filler"]]],
  ["incidents", "Incidents and handover notes", [
    ["inc-1", "Incident open: Infeed jam on Filler 1 (F-231), severity 2", "/incidents/inc-demo"],
    ["hand-1", "Handover (Ana to Raj) on Infeed jam: cam looks worn, replace it first thing", "/incidents/inc-demo"]]],
  ["quality", "Quality", [["scrap", "Scrap 40 units (1.1% of output)", null]]],
  ["process", "Process flags", [["flag-1", "Out of spec at 11:20: Filler 1, Fill temp: Fill temp above USL", null]]],
  ["parts", "Parts used", [["part-1", "Part used: 1756-IF16 x1 on Infeed jam", "/incidents/inc-demo"]]],
  ["actions", "Open actions", [["iact-1", "Open action: Replace infeed cam (Infeed jam), due 2026-12-10", "/incidents/inc-demo"]]],
];

function sections(): Section[] {
  let n = 0;
  return FACTS.map(([key, title, facts]) => ({
    key, title, facts: facts.map(([id, text, href]) => ({ id, label: `F${++n}`, text, href })),
  }));
}

function summary(r: ShiftReport): string {
  const facts = r.sections.flatMap((s) => s.facts);
  const by = new Map(facts.map((f) => [f.id, f.label]));
  const head = [`Shift report: ${r.line.name}, ${r.shift_name}`, "2026-12-08 06:00 to 2026-12-08 14:00 UTC",
    `Status: ${r.status}${r.signed_name ? ` · Signed by ${r.signed_name}` : ""}${r.acknowledged_name ? ` · Acknowledged by ${r.acknowledged_name}` : ""}`, "",
    r.narrative.origin === "ai" ? `Summary (${r.narrative.label})` : "Summary (written by a person)",
    ...r.narrative.lines.map((l) => `- ${l.text}${l.cites.length ? ` [${l.cites.map((c) => by.get(c) ?? c).join(", ")}]` : ""}`),
    "", "Facts (fixed rules)", ...facts.map((f) => `[${f.label}] ${f.text}`)];
  if (r.lead_notes) head.push("", `Lead notes: ${r.lead_notes}`);
  if (r.safety.events != null) head.push(`Safety events reported by the lead: ${r.safety.events}`);
  return head.join("\n") + "\n";
}

let report: ShiftReport | null = null;

export function mockReport(lineId = "line-a1", lineName = "Filler line 1"): ShiftReport {
  if (report && report.line.id === lineId) return report;
  const secs = sections();
  const label = (id: string) => secs.flatMap((s) => s.facts).find((f) => f.id === id)!.label;
  const line = (text: string, cites: string[]) => ({ text, cites, cite_labels: cites.map(label) });
  report = {
    id: "rep-demo", href: `/lines/${lineId}/shift?report=rep-demo`, line: { id: lineId, name: lineName },
    shift_name: "A", shift_day: "2026-12-08", start_at: "2026-12-08T06:00:00Z", end_at: "2026-12-08T14:00:00Z",
    status: "draft", tiles: TILES.map((t) => t.key === "safety"
      ? { ...t, status: "no_data", value: null, display: "—", reasons: ["No shift lead has reported safety for this period yet"] } : t),
    numbers: { good: 3600, scrap: 14, parts_not_read: sampleNotRead("2026-12-08", "07") }, sections: secs,
    narrative: {
      origin: "ai", label: "AI suggestion · needs review · every line cites the shift facts", status: "ok", lines: [
        line("The line made 3600 of 4000 planned, 90.0% of plan.", ["output"]),
        line("Bottle jams on Filler 1 were the biggest loss, 30 min in 2 stops.", ["loss-1"]),
        line("The infeed jam incident is still open; replace the worn cam first thing.", ["inc-1", "hand-1"]),
        line("Fill temperature went above its upper spec limit once.", ["flag-1"]),
      ], dropped: ["Output was 3900 units.: numbers 3900 are not in the cited facts"], model: "demo",
    },
    lead_notes: null, safety: { events: null, notes: null }, edits: [], built_at: "2026-12-08T14:00:30Z",
    signed_name: null, signed_at: null, acknowledged_name: null, acknowledged_at: null,
    can_edit: true, can_sign: false, can_acknowledge: false, summary_text: "",
  };
  report.summary_text = summary(report);
  return report;
}

export function mockOverview(lineId: string, lineName: string): ShiftOverview {
  const r = mockReport(lineId, lineName);
  const item = { id: r.id, href: r.href, shift_name: r.shift_name, shift_day: r.shift_day, start_at: r.start_at,
    end_at: r.end_at, status: r.status, red_tiles: r.tiles.filter((t) => t.status === "red").map((t) => t.key) };
  return {
    line: { id: lineId, name: lineName },
    calendar: { line_id: lineId, tz: "UTC", is_default: false, planned_output: 4000,
      shifts: [{ name: "A", start: "06:00", end: "14:00" }, { name: "B", start: "14:00", end: "22:00" },
        { name: "C", start: "22:00", end: "06:00" }],
      thresholds: { max_safety_events: 0, max_scrap_rate: 0.02, max_spec_flags: 0, min_attainment: 0.95,
        max_unplanned_minutes: 45 } },
    now: "2026-12-08T15:10:00Z",
    current: { name: "B", day: "2026-12-08", start: "2026-12-08T14:00:00Z", end: "2026-12-08T22:00:00Z", key: "2026-12-08 B" },
    last_ended: { name: "A", day: "2026-12-08", start: r.start_at, end: r.end_at, key: "2026-12-08 A" },
    last_report: item, needs_build: false,
    reports: [item, { ...item, id: "rep-c", shift_name: "C", shift_day: "2026-12-07", start_at: "2026-12-07T22:00:00Z",
      end_at: "2026-12-08T06:00:00Z", status: "acknowledged", red_tiles: ["cost"] }],
  };
}

export function mockEdit(e: ReportEdit): ShiftReport {
  const r = mockReport();
  const fields: string[] = [];
  if (e.narrative_text !== undefined) {
    const lines = (e.narrative_text ?? "").split("\n").map((s) => s.replace(/^[\s\-•]+/, "").trim()).filter(Boolean);
    r.narrative = { origin: "person", label: "Edited by a person", status: r.narrative.status, dropped: [],
      lines: lines.map((text) => ({ text, cites: [], cite_labels: [] })) };
    fields.push("narrative");
  }
  if (e.lead_notes !== undefined) { r.lead_notes = e.lead_notes || null; fields.push("lead_notes"); }
  if (e.safety_events !== undefined || e.safety_notes !== undefined) {
    if (e.safety_events !== undefined) r.safety.events = e.safety_events;
    if (e.safety_notes !== undefined) r.safety.notes = e.safety_notes || null;
    fields.push("safety");
    if (typeof r.safety.events === "number") {
      const over = r.safety.events > 0;
      r.tiles = r.tiles.map((t) => t.key !== "safety" ? t : { ...t, status: over ? "red" : "green",
        value: r.safety.events, display: String(r.safety.events),
        reasons: over ? [`${r.safety.events} safety events reported, limit 0`] : [] });
    }
  }
  const at = new Date().toISOString();
  r.edits = [...r.edits, ...fields.map((field) => ({ at, by_name: e.by_name ?? null, field }))];
  r.can_sign = typeof r.safety.events === "number";
  r.summary_text = summary(r);
  return { ...r };
}

export function mockSign(name: string): ShiftReport {
  const r = mockReport();
  Object.assign(r, { status: "signed", signed_name: name, signed_at: new Date().toISOString(), can_edit: false,
    can_sign: false, can_acknowledge: true });
  r.summary_text = summary(r);
  return { ...r };
}

export function mockAcknowledge(name: string): ShiftReport {
  const r = mockReport();
  Object.assign(r, { status: "acknowledged", acknowledged_name: name, acknowledged_at: new Date().toISOString(),
    can_acknowledge: false });
  r.summary_text = summary(r);
  return { ...r };
}

const ACT = (o: Partial<MeetingAction> & Pick<MeetingAction, "id" | "title">): MeetingAction => ({
  category: "other", owner_name: null, due_on: null, status: "open", state: "open", carried: false,
  problem_key: null, meeting_day: "2026-12-08", incident_action_id: null, incident_id: null, incident_title: null,
  incident_href: null, created_at: "2026-12-08T07:30:00Z", done_at: null, ...o,
});

let actions: MeetingAction[] = [
  ACT({ id: "ma-1", title: "Clean the infeed photo eye at every shift start", category: "delivery",
    owner_name: "Raj", due_on: "2026-12-07", state: "overdue", carried: true, meeting_day: "2026-12-07",
    problem_key: "m-filler|JAM" }),
  ACT({ id: "ma-2", title: "Replace infeed cam", category: "delivery", owner_name: "Ana", due_on: "2026-12-10",
    incident_action_id: "ia-1", incident_id: "inc-demo", incident_title: "Infeed jam", incident_href: "/incidents/inc-demo" }),
  ACT({ id: "ma-3", title: "Check label web tension setting", category: "quality", owner_name: "Lee",
    due_on: "2026-12-09", carried: true, meeting_day: "2026-12-07" }),
];

export const MOCK_BOARD: MeetingBoard = {
  line: { id: "line-a1", name: "Filler line 1" }, today: "2026-12-08",
  window_start: "2026-12-07T15:00:00Z", window_end: "2026-12-08T15:00:00Z",
  tiles: TILES.map((t): Tile => t.key === "cost" ? { ...t, status: "red", value: 145, display: "145 min",
    reasons: ["145 min unplanned downtime, limit 135 min"],
    rule: "Red when unplanned downtime is above 45 min per shift (135 min for this period)" } : t)
.map((t): Tile => t.key === "quality" ? { ...t, status: "green", reasons: [] } : t),
  numbers: {},
  trend: ["2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05", "2026-12-06", "2026-12-07", "2026-12-08"].map((day, i) => ({
    day, statuses: {
      safety: i === 0 ? "no_data" : "green", quality: i === 3 ? "red" : "green",
      delivery: i % 3 === 1 ? "red" : i === 6 ? "red" : "green", cost: i >= 5 ? "red" : "green",
    },
  })),
  problems: [
    { key: "m-filler|JAM", label: "Filler 1 · Bottle jam", machine_id: "m-filler", machine_name: "Filler 1",
      machine_href: "/machines/m-filler", reason_code: "JAM", reason_text: "Bottle jam", minutes: 85, events: 6, action: null },
    { key: "m-labeller|LBL", label: "Labeller 1 · Label web break", machine_id: "m-labeller", machine_name: "Labeller 1",
      machine_href: "/machines/m-labeller", reason_code: "LBL", reason_text: "Label web break", minutes: 40, events: 3, action: null },
    { key: "|AIR", label: "Line · Low air pressure", machine_id: null, machine_name: null, machine_href: null,
      reason_code: "AIR", reason_text: "Low air pressure", minutes: 20, events: 1, action: null },
  ],
  actions: [], overdue: 0, carried: 0,
  incident_actions: [{ id: "ia-2", title: "Add a spare cam to the storeroom min/max", due_on: null,
    incident_id: "inc-demo", incident_title: "Infeed jam", incident_href: "/incidents/inc-demo" }],
  last_report: null, calendar_is_default: false,
};

export function mockBoard(lineId: string, lineName: string): MeetingBoard {
  const acts = actions.filter((a) => a.status === "open" || a.done_at);
  const byKey = new Map(acts.filter((a) => a.problem_key && a.status === "open").map((a) => [a.problem_key!, a]));
  const linked = new Set(actions.map((a) => a.incident_action_id).filter(Boolean));
  return {
    ...MOCK_BOARD, line: { id: lineId, name: lineName }, actions: acts,
    problems: MOCK_BOARD.problems.map((p) => ({ ...p, action: byKey.get(p.key) ?? null })),
    overdue: acts.filter((a) => a.state === "overdue").length, carried: acts.filter((a) => a.carried).length,
    incident_actions: MOCK_BOARD.incident_actions.filter((x) => !linked.has(x.id)),
  };
}

export function mockAddAction(body: NewMeetingAction): MeetingAction {
  const ia = MOCK_BOARD.incident_actions.find((x) => x.id === body.incident_action_id);
  const due = body.due_on ?? null;
  const a = ACT({
    id: `ma-${Date.now()}`, title: ia?.title ?? body.title ?? "", category: body.category ?? "other",
    owner_name: body.owner_name ?? null, due_on: due, state: due && due < MOCK_BOARD.today ? "overdue" : "open",
    problem_key: body.problem_key ?? null, incident_action_id: ia?.id ?? null, incident_id: ia?.incident_id ?? null,
    incident_title: ia?.incident_title ?? null, incident_href: ia?.incident_href ?? null,
  });
  actions = [...actions, a];
  return a;
}

export function mockUpdateAction(id: string, patch: Partial<MeetingAction>): MeetingAction {
  actions = actions.map((a) => {
    if (a.id !== id) return a;
    const n = { ...a, ...patch };
    n.done_at = n.status === "done" ? new Date().toISOString() : null;
    n.state = n.status !== "open" ? n.status : n.due_on && n.due_on < MOCK_BOARD.today ? "overdue" : "open";
    return n;
  });
  return actions.find((a) => a.id === id)!;
}

/** The report behind one overview row: its own id and shift, so two shifts on a day never share a key (brief 265). */
export function mockReportById(id: string, lineId = "line-a1", lineName = "Filler line 1"): ShiftReport {
  const base = mockReport(lineId, lineName);
  const row = mockOverview(lineId, lineName).reports.find((r) => r.id === id);
  if (!row || row.id === base.id) return base;
  return { ...base, id: row.id, href: row.href, shift_name: row.shift_name, shift_day: row.shift_day, start_at: row.start_at,
    end_at: row.end_at, status: row.status };
}
