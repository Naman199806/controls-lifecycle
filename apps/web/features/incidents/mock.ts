/** Offline incidents (no API configured): an in-memory copy of the rules the API enforces, seeded with a
 *  synthetic breakdown on the demo filler and one resolved incident for "Seen before". Kept for the session. */
import { demoOpenStops } from "../../lib/mock/demo-line";
import { loadSession, saveSession } from "../../lib/session-state";
import { closeBlockers } from "./logic";
import type {
  ActionItem, ActionKind, ActionStatus, GenerateResult, Incident, IncidentEvent, IncidentStatus, IncidentView,
  NewEvent, NewIncident, Prefill, Similar, StatusResult, SummaryVersion,
} from "./types";

const YOU = "mock-user-you";
const ANA = "mock-user-ana";
const SEVERITY = ["", "Line down", "Machine down", "Degraded", "Minor"];
const MACHINES: Record<string, { name: string; line_id: string; line_name: string }> = {
  "mach-filler": { name: "Filler PLC cell", line_id: "line-a1", line_name: "Filler line 1" },
  "mach-press": { name: "Cap press", line_id: "line-a1", line_name: "Filler line 1" },
  "mach-robot": { name: "Palletizing robot", line_id: "line-a1", line_name: "Filler line 1" },
};

interface Db {
  incidents: Incident[];
  events: Record<string, IncidentEvent[]>;
  actions: ActionItem[];
  summaries: Record<string, SummaryVersion[]>;
  seq: number;
}

let db: Db | null = null;
const iso = (ms: number) => new Date(ms).toISOString();

function id(prefix: string): string {
  const d = state();
  d.seq += 1;
  return `${prefix}-${String(d.seq).padStart(4, "0")}`;
}

function incident(x: Partial<Incident> & Pick<Incident, "id" | "title" | "started_at">): Incident {
  const m = x.machine_id ? MACHINES[x.machine_id] : undefined;
  const sev = x.severity ?? 2;
  const code = x.fault_code ?? null;
  return {
    status: "open", severity: sev, severity_label: SEVERITY[sev], fault_code: code, machine_id: null,
    machine_name: m?.name ?? null, line_id: m?.line_id ?? null, line_name: m?.line_name ?? null, resolved_at: null,
    closed_at: null, downtime_event_id: null, opened_by: YOU, owner_id: YOU, summary: null, fix_text: null,
    created_at: x.started_at, updated_at: x.started_at, href: `/incidents/${x.id}`,
    links: {
      machine: x.machine_id ? `/machines/${x.machine_id}` : null,
      fault_code: x.machine_id && code ? `/machines/${x.machine_id}/troubleshoot?code=${encodeURIComponent(code)}` : null,
      downtime: null,
    },
    ...x,
  };
}

function event(incidentId: string, x: Partial<IncidentEvent> & Pick<IncidentEvent, "kind" | "ts">): IncidentEvent {
  const labels: Record<string, string> = { note: "Note", observation: "Observed", action: "Tried", check: "Checked",
    part_used: "Part used", handover: "Handover", status_change: "Status", measurement: "Measurement", photo: "Photo",
    ai_suggestion: "AI suggestion" };
  return {
    id: x.id ?? `${incidentId}-ev-${Math.random().toString(16).slice(2, 10)}`, kind_label: labels[x.kind], text: "",
    result: null, data: {}, author_id: YOU, author_name: null, mine: (x.author_id ?? YOU) === YOU, backdated: false,
    backdate_reason: null, corrects: null, superseded_by: null, gap_seconds: null, created_at: x.ts, ...x,
  };
}

function seed(): Db {
  const now = Date.now();
  const start = now - 52 * 60_000;
  // Brief 167: the open stop is the one the line Overview lists too (lib/mock/demo-line.ts).
  const [shared] = demoOpenStops(now);
  const open = incident({ id: shared.id, title: shared.title, machine_id: shared.machine_id,
    severity: shared.severity, fault_code: shared.fault_code, started_at: shared.started_at, owner_id: YOU });
  const ev = (min: number, x: Partial<IncidentEvent> & Pick<IncidentEvent, "kind">) =>
    event(open.id, { ts: iso(start + min * 60_000), author_id: ANA, author_name: "Ana (day shift)", ...x });
  const events = [
    ev(0, { id: "e-open", kind: "status_change", text: "Incident opened", data: { from: null, to: "open" } }),
    ev(2, { id: "e-obs", kind: "observation", text: "Bottles down at the infeed star wheel when it faulted" }),
    ev(6, { id: "e-chk", kind: "check", text: "Infeed photo eye clean and aligned", result: "worked" }),
    ev(11, { id: "e-try", kind: "action", text: "Reset the star wheel overload clutch", result: "did_not_work" }),
    ev(19, { id: "e-air", kind: "measurement", text: "Air at the valve island", data: { value: 5.8, unit: "bar" } }),
    ev(27, { id: "e-part", kind: "part_used", text: "Swapped the infeed input card", data: { catalog: "1756-IF16", series: "B", qty: 1 } }),
    ev(34, { id: "e-try2", kind: "action", text: "Ran 20 bottles slowly after the card swap", result: "partial" }),
    ev(45, { id: "e-hand", kind: "handover", text: "Where we are: cam lobe on the infeed looks worn, jams every ~40 bottles. Next step: measure the cam and fit the spare if worn.",
      data: { from: "Ana (day shift)", to: "You (night shift)", to_user_id: YOU } }),
  ];
  const oldStart = now - 9 * 86400_000;
  const old = incident({ id: "inc-demo-old", title: "Filler PLC cell: bottles falling at infeed", machine_id: "mach-filler",
    severity: 2, fault_code: "F-231", started_at: iso(oldStart), status: "resolved", resolved_at: iso(oldStart + 95 * 60_000),
    fix_text: "Replaced the worn infeed cam; jams stopped",
    summary: "What happened\n- F-231 jams at the infeed every few minutes. [E2]\n\nWhat was tried and the result\n- Clutch reset did not help. [E3]\n\nCurrent state\n- Resolved: worn cam replaced. [E4]\n\nNext step\n- Add the cam to the 6-monthly PM. [E4]" });
  return {
    incidents: [open, old],
    events: { [open.id]: events, [old.id]: [
      event(old.id, { id: "o1", kind: "status_change", ts: iso(oldStart), text: "Incident opened", data: { from: null, to: "open" } }),
      event(old.id, { id: "o2", kind: "observation", ts: iso(oldStart + 5 * 60_000), text: "Jams every few minutes" }),
      event(old.id, { id: "o3", kind: "action", ts: iso(oldStart + 20 * 60_000), text: "Reset clutch", result: "did_not_work" }),
      event(old.id, { id: "o4", kind: "status_change", ts: iso(oldStart + 95 * 60_000), text: "Resolved: Replaced the worn infeed cam", data: { from: "open", to: "resolved" } }),
    ] },
    actions: [{
      id: "act-demo-1", incident_id: open.id, incident_title: open.title, incident_href: open.href, machine_id: "mach-filler",
      kind: "containment", title: "Check every 50th bottle at the infeed until the cam is replaced", owner_id: YOU,
      due_on: iso(now + 86400_000).slice(0, 10), status: "open", source_event_id: "e-hand", deferred_reason: null,
      work_order_id: null, work_order_external_id: null, created_at: iso(start + 46 * 60_000), done_at: null,
    }],
    summaries: {},
    seq: 0,
  };
}

function state(): Db {
  if (!db) db = loadSession<Db>(KEY) ?? seed();
  return db;
}
const KEY = "racklore.mock.incidents.v1";
const persist = () => saveSession(KEY, db);

/** Test hook: start again from the seed. */
export function resetMock() { db = null; }

function find(incidentId: string): Incident {
  const i = state().incidents.find((x) => x.id === incidentId);
  if (!i) throw new Error("Incident not found");
  return i;
}

function put(i: Incident): Incident {
  const d = state();
  const next = { ...i, updated_at: new Date().toISOString() };
  d.incidents = d.incidents.map((x) => (x.id === i.id ? next : x));
  persist();
  return next;
}

function sorted(events: IncidentEvent[]): IncidentEvent[] {
  return [...events].sort((a, b) => (a.ts === b.ts ? (a.id < b.id ? -1 : 1) : a.ts < b.ts ? -1 : 1));
}

export function mockList(status?: IncidentStatus[], machineId?: string): Incident[] {
  return state().incidents.filter((i) => (!status?.length || status.includes(i.status))
    && (!machineId || i.machine_id === machineId));
}

export function mockView(incidentId: string): IncidentView {
  const i = find(incidentId);
  const raw = sorted(state().events[incidentId] ?? []);
  const fixedBy = new Map<string, string>();
  for (const e of raw) if (e.corrects) fixedBy.set(e.corrects, e.id);
  const people: string[] = [];
  const names = new Map<string, string>();
  const tries = { worked: 0, did_not_work: 0, partial: 0 };
  let handover: IncidentEvent | null = null;
  const parts: IncidentView["parts"] = [];
  const events = raw.map((e, n) => {
    const ev = { ...e, superseded_by: fixedBy.get(e.id) ?? null,
      gap_seconds: n ? Math.round((Date.parse(e.ts) - Date.parse(raw[n - 1].ts)) / 1000) : null };
    if (ev.author_id && !people.includes(ev.author_id)) people.push(ev.author_id);
    if (ev.author_id && ev.author_name) names.set(ev.author_id, ev.author_name);
    if (!ev.superseded_by) {
      if (ev.result) tries[ev.result] += 1;
      if (ev.kind === "handover") handover = ev;
      if (ev.kind === "part_used") {
        const d = ev.data as { catalog: string; series?: string; qty?: number };
        parts.push({ catalog: d.catalog, series: d.series ?? null, qty: d.qty ?? 1, manufacturer: null, event_id: ev.id,
          lifecycle_status: d.catalog === "1756-IF16" ? "active_mature" : null,
          lifecycle_source: d.catalog === "1756-IF16" ? "https://vendor.example.com/lifecycle (sample)" : null,
          on_shelf: d.catalog === "1756-IF16" ? 1 : 0 });
      }
    }
    return ev;
  });
  const end = i.resolved_at ?? i.closed_at ?? new Date().toISOString();
  const actions = state().actions.filter((a) => a.incident_id === incidentId);
  const versions = state().summaries[incidentId] ?? [];
  return {
    ...i, events, actions, current_summary: versions[versions.length - 1] ?? null, handover, parts,
    people: people.map((u) => ({ user_id: u, name: u === YOU ? "You" : names.get(u) ?? null, is_you: u === YOU })),
    tries, downtime_seconds: Math.max(0, Math.round((Date.parse(end) - Date.parse(i.started_at)) / 1000)),
    close_blockers: closeBlockers(actions).map((a) => a.id), as_of: new Date().toISOString(), refresh_seconds: 10,
  };
}

function similarTo(machineId: string | null, code: string | null, exclude?: string): Similar[] {
  const key = (c: string | null) => (c ?? "").toUpperCase().replace(/[^A-Z0-9]/g, "");
  return state().incidents
    .filter((x) => (x.status === "resolved" || x.status === "closed") && x.id !== exclude)
    .map((x) => {
      const reasons: string[] = [];
      if (machineId && x.machine_id === machineId) reasons.push("Same machine");
      if (code && key(x.fault_code) === key(code)) reasons.push(`Same fault code ${x.fault_code}`);
      return { incident: x, score: reasons.length * 3, reasons };
    })
    .filter((x) => x.reasons.length)
    .sort((a, b) => b.score - a.score);
}

export function mockSimilar(incidentId: string): Similar[] {
  const i = find(incidentId);
  return similarTo(i.machine_id, i.fault_code, i.id);
}

export function mockSearch(q: string): Similar[] {
  const words = q.toLowerCase().split(/\s+/).filter((w) => w.length >= 3);
  if (!words.length) return [];
  return state().incidents
    .filter((x) => x.status === "resolved" || x.status === "closed")
    .filter((x) => words.every((w) => `${x.title} ${x.fix_text ?? ""} ${x.summary ?? ""}`.toLowerCase().includes(w)))
    .map((x) => ({ incident: x, score: 1, reasons: ["Similar words in the record"] }));
}

export function mockPrefill(machineId: string | null, code: string | null, source: string | null): Prefill {
  const m = machineId ? MACHINES[machineId] : undefined;
  const live = source === "live" && machineId === "mach-filler";
  const fault = code ?? (live ? "F-231" : null);
  const title = m ? (live ? `${m.name} faulted: Infeed jam` : `${m.name} breakdown${fault ? ` (${fault})` : ""}`) : "";
  return {
    title, machine_id: m ? machineId : null, machine_name: m?.name ?? null, line_id: m?.line_id ?? null, fault_code: fault,
    started_at: new Date(Date.now() - (live ? 12 * 60_000 : 0)).toISOString(), severity: 2, downtime_event_id: null,
    source: live ? "live" : m ? (source === "troubleshoot" ? "troubleshoot" : "machine") : "blank",
    live_state: live ? "faulted" : null, seen_before: m || fault ? similarTo(machineId, fault) : [],
  };
}

export function mockCreate(body: NewIncident): Incident {
  const newId = id("inc-mock");
  const started = body.started_at ?? new Date().toISOString();
  const i = incident({ id: newId, title: body.title, machine_id: body.machine_id ?? null, severity: body.severity,
    fault_code: body.fault_code ? body.fault_code.trim().toUpperCase() : null, started_at: started,
    created_at: new Date().toISOString() });
  state().incidents = [i, ...state().incidents];
  state().events[newId] = [event(newId, { kind: "status_change", ts: new Date().toISOString(), text: "Incident opened",
    data: { from: null, to: "open" } })];
  persist();
  return i;
}

export function mockLog(incidentId: string, body: NewEvent): IncidentEvent {
  const i = find(incidentId);
  if (i.status === "closed") throw new Error("A closed incident is read-only.");
  const e = event(incidentId, { kind: body.kind, ts: body.ts ?? new Date().toISOString(), text: body.text ?? "",
    result: body.result ?? null, data: { ...(body.data ?? {}), ...(body.author_name ? { author_name: body.author_name } : {}) },
    author_name: body.author_name ?? null, backdated: Boolean(body.backdate_reason), backdate_reason: body.backdate_reason ?? null,
    corrects: body.corrects ?? null, created_at: new Date().toISOString() });
  state().events[incidentId] = [...(state().events[incidentId] ?? []), e];
  put(i);
  return e;
}

export function mockPhoto(incidentId: string, file: File, caption: string, authorName: string | null): IncidentEvent {
  const url = typeof URL !== "undefined" && "createObjectURL" in URL ? URL.createObjectURL(file) : "";
  return mockLog(incidentId, { kind: "photo", text: caption, data: { photo_ref: url, media_type: file.type, local_url: url },
    author_name: authorName });
}

export function mockStatus(incidentId: string, to: IncidentStatus, opts: { fixText?: string; note?: string;
  defer?: Array<{ action_id: string; reason: string }> }): StatusResult {
  const i = find(incidentId);
  if (to === "resolved" && !opts.fixText?.trim()) throw new Error("Say briefly what fixed it before resolving.");
  if (to === "closed") {
    for (const d of opts.defer ?? []) {
      state().actions = state().actions.map((a) => (a.id === d.action_id ? { ...a, deferred_reason: d.reason } : a));
    }
    if (closeBlockers(state().actions.filter((a) => a.incident_id === incidentId)).length) {
      throw new Error("Every containment item must be done or explicitly deferred before closing.");
    }
  }
  const now = new Date().toISOString();
  const next = put({ ...i, status: to, fix_text: to === "resolved" ? opts.fixText!.trim() : i.fix_text,
    resolved_at: to === "resolved" ? now : to === "open" ? null : i.resolved_at, closed_at: to === "closed" ? now : i.closed_at });
  const label = { open: "Reopened", monitoring: "Monitoring", resolved: "Resolved", closed: "Closed" }[to];
  const body = to === "resolved" ? opts.fixText : opts.note;
  state().events[incidentId] = [...(state().events[incidentId] ?? []), event(incidentId, { kind: "status_change", ts: now,
    text: body ? `${label}: ${body}` : label, data: { from: i.status, to } })];
  return { incident: next, summary_status: "skipped" };
}

/** Offline stand-in for the AI summary: built by fixed rules from the log, labelled as sample data. */
export function mockGenerate(incidentId: string): GenerateResult {
  const v = mockView(incidentId);
  const live = v.events.filter((e) => !e.superseded_by);
  if (!live.length) return { ai_status: "no_events", message: "Nothing is logged yet.", summary: null };
  const first = live.find((e) => e.kind === "observation") ?? live[0];
  const tries = live.filter((e) => e.kind === "action" || e.kind === "check");
  const words = { worked: "worked", did_not_work: "did not work", partial: "partly worked" } as const;
  const sections = [
    { key: "what_happened", title: "What happened", lines: [{ text: first.text || v.title, cites: [first.id] }] },
    { key: "tried", title: "What was tried and the result",
      lines: tries.map((e) => ({ text: `${e.text}${e.result ? `: ${words[e.result]}` : ""}.`, cites: [e.id] })) },
    { key: "current_state", title: "Current state", lines: v.handover ? [{ text: v.handover.text.split("Next step")[0].trim(), cites: [v.handover.id] }] : [] },
    { key: "next_step", title: "Next step", lines: v.handover && /next step/i.test(v.handover.text)
      ? [{ text: v.handover.text.slice(v.handover.text.search(/next step/i)).replace(/^next step:?\s*/i, ""), cites: [v.handover.id] }] : [] },
  ];
  const text = sections.map((s) => `${s.title}\n${s.lines.map((l) => `- ${l.text}`).join("\n") || "- Nothing in the log yet."}`).join("\n\n");
  const version: SummaryVersion = {
    id: id("sum"), origin: "ai", label: "Sample summary (offline) · needs review", text,
    body: { label: "Sample summary (offline)", sections, dropped: [],
      suggested_actions: v.handover ? [{ kind: "preventive", title: "Add the infeed cam to the preventive maintenance plan", cites: [v.handover.id] }] : [] },
    model: null, created_by: YOU, created_at: new Date().toISOString(),
  };
  state().summaries[incidentId] = [...(state().summaries[incidentId] ?? []), version];
  put({ ...find(incidentId), summary: text });
  return { ai_status: "ok", message: null, summary: version };
}

export function mockEditSummary(incidentId: string, text: string): SummaryVersion {
  const version: SummaryVersion = { id: id("sum"), origin: "person", label: "Edited by a person", text, body: {},
    model: null, created_by: YOU, created_at: new Date().toISOString() };
  state().summaries[incidentId] = [...(state().summaries[incidentId] ?? []), version];
  put({ ...find(incidentId), summary: text });
  return version;
}

export function mockVersions(incidentId: string): SummaryVersion[] {
  return state().summaries[incidentId] ?? [];
}

export function mockAddAction(incidentId: string, body: { kind: ActionKind; title: string; due_on?: string | null;
  source_event_id?: string | null }): ActionItem {
  const i = find(incidentId);
  const a: ActionItem = { id: id("act"), incident_id: i.id, incident_title: i.title, incident_href: i.href,
    machine_id: i.machine_id, kind: body.kind, title: body.title, owner_id: YOU, due_on: body.due_on ?? null,
    status: "open", source_event_id: body.source_event_id ?? null, deferred_reason: null, work_order_id: null,
    work_order_external_id: null, created_at: new Date().toISOString(), done_at: null };
  state().actions = [...state().actions, a];
  return a;
}

export function mockUpdateAction(actionId: string, patch: { status?: ActionStatus; due_on?: string | null }): ActionItem {
  let out: ActionItem | null = null;
  state().actions = state().actions.map((a) => {
    if (a.id !== actionId) return a;
    out = { ...a, ...patch, done_at: patch.status === "done" ? new Date().toISOString() : patch.status ? null : a.done_at };
    return out;
  });
  if (!out) throw new Error("Action item not found");
  return out;
}

export function mockWorkOrder(actionId: string): ActionItem {
  const a = state().actions.find((x) => x.id === actionId);
  if (!a) throw new Error("Action item not found");
  if (a.work_order_id) return a;
  const next = { ...a, work_order_id: `mock-wo-${actionId}`, work_order_external_id: `INC-${actionId.replace(/\W/g, "").slice(-10).toUpperCase()}` };
  state().actions = state().actions.map((x) => (x.id === actionId ? next : x));
  return next;
}

export function mockOpenActions(machineId?: string): ActionItem[] {
  return state().actions.filter((a) => a.status === "open" && !a.deferred_reason && (!machineId || a.machine_id === machineId));
}

export function mockActions(incidentId: string): ActionItem[] {
  return state().actions.filter((a) => a.incident_id === incidentId);
}
