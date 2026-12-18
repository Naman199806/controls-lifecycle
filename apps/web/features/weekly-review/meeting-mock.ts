/** Offline sample of the meeting (no API configured): the same shapes the server sends, kept in memory for the session.
 *  The agenda is built from the sample review with the same fixed rules in miniature; numbers are invented, not a plant's. */
import { sampleReview } from "./mock";
import type { Capture, Meeting, MeetingAction, MeetingItem, MeetingSummary, Person, Scope } from "./meeting-types";
import type { ItemPatch } from "./meeting-api";

interface Store { meeting: Meeting; carried: Meeting["carried"]; actions: MeetingAction[]; sent: boolean }
const meetings = new Map<string, Store>();
let seq = 1;
const uid = () => `sample-${seq++}`;
const today = () => new Date().toISOString().slice(0, 10);

function agenda(scope: Scope, monday: string): MeetingItem[] {
  const r = sampleReview(scope.kind === "line" ? scope.ref : "line-1", monday).report;
  const items: Omit<MeetingItem, "id" | "position">[] = [];
  const mk = (kind: string, title: string, rule: string, facts: Record<string, unknown>[], planned: number) =>
    items.push({ kind, title, rule, facts, planned_seconds: planned, spent_seconds: 0, notes: "", hidden: false, added_by_owner: false });
  mk("last_actions", "Last week's actions", "Actions from last week's meeting that are not closed: each is done, late or still open.",
    [{ id: "sample-prev", text: "Replace the infeed sensor", owner_name: "Ana", due_on: addDays(monday, -3), state: "late", ticket_number: "#1042" }], 120);
  const moved = r.kpis.filter((k) => k.vs_last_points != null && Math.abs(k.vs_last_points) >= 0.5)
    .sort((a, b) => Math.abs(b.vs_last_points!) - Math.abs(a.vs_last_points!)).slice(0, 3);
  if (moved.length) mk("kpis", "KPIs against goals", "KPIs that moved 0.5 points or more since last week; the 3 biggest moves, against their goal.",
    moved.map((k) => ({ key: k.key, label: k.label, value: (k.value ?? 0) * 100, vs_last_points: k.vs_last_points, target: 80, gap_to_goal: (k.value ?? 0) * 100 - 80 })), 180);
  mk("losses", "Top losses", "The 3 biggest losses of the week by minutes (the loss tree of the weekly review).",
    r.losses.items.slice(0, 3).map((l) => ({ key: l.key, label: l.label, minutes: l.minutes, stops: l.stops })), 240);
  if (r.projects.at_risk.length) mk("projects", "Projects at risk", "Projects whose health is at risk or off track (project health rules, brief 238), worst first.",
    r.projects.at_risk.map((p) => ({ id: p.id, title: p.title, health: "at_risk", owner: p.owner, due_date: p.due_date, reason: p.reason })), 180);
  return items.map((x, i) => ({ ...x, id: uid(), position: i }));
}

const addDays = (iso: string, n: number) => new Date(Date.parse(`${iso}T00:00:00Z`) + n * 86_400_000).toISOString().slice(0, 10);
const need = (id: string): Store => { const s = meetings.get(id); if (!s) throw new Error("Meeting not found"); return s; };
const view = (s: Store): Meeting => ({ ...s.meeting, actions: s.actions, carried: s.carried, planned_seconds: s.meeting.items.filter((i) => !i.hidden).reduce((n, i) => n + i.planned_seconds, 0) });

export async function open(scope: Scope, week: string | null, authorName: string): Promise<Meeting> {
  const monday = week ?? "2026-12-07";
  const key = `${scope.kind}|${scope.ref}|${monday}`;
  const found = [...meetings.values()].find((m) => m.meeting.id === key);
  if (found) return view(found);
  const items = agenda(scope, monday);
  const have = new Set(items.map((i) => i.kind));
  const meeting: Meeting = {
    id: key, plant_id: scope.plantId ?? "plant-1", scope_kind: scope.kind, scope_ref: scope.ref, scope_name: scope.name ?? "Packaging line 2 (sample)",
    week_start: monday, status: "planned", attendees: [], started_at: null, closed_at: null, summary_sent_at: null, owner_name: authorName, is_owner: true,
    items, actions: [], carried: [], quiet: ["Overdue tickets", "Line book approvals"].filter((t) => !have.has(t === "Overdue tickets" ? "tickets" : "book")),
    planned_seconds: 0, created: true,
  };
  const s: Store = { meeting, carried: items[0]?.kind === "last_actions" ? [{
    id: "sample-prev", text: "Replace the infeed sensor", owner_name: "Ana", due_on: addDays(monday, -3), state: "late", reason: "", ticket_id: null, ticket_number: "#1042", from_week: addDays(monday, -7),
  }] : [], actions: [], sent: false };
  meetings.set(key, s);
  return view(s);
}

export async function get(id: string): Promise<Meeting> { return view(need(id)); }
export async function attendance(id: string, people: Person[]): Promise<Meeting> { const s = need(id); s.meeting = { ...s.meeting, attendees: people.map((p) => ({ ...p })) }; return view(s); }
export async function start(id: string): Promise<Meeting> { const s = need(id); s.meeting = { ...s.meeting, status: "live", started_at: new Date().toISOString() }; return view(s); }
export async function close(id: string): Promise<Meeting> { const s = need(id); s.meeting = { ...s.meeting, status: "closed", closed_at: new Date().toISOString() }; return view(s); }

export async function addItem(id: string, title: string, planned: number): Promise<MeetingItem> {
  const s = need(id);
  const item: MeetingItem = { id: uid(), position: s.meeting.items.length, kind: "custom", title, rule: "Added by the owner of the meeting.", facts: [], planned_seconds: planned, spent_seconds: 0, notes: "", hidden: false, added_by_owner: true };
  s.meeting = { ...s.meeting, items: [...s.meeting.items, item] };
  return item;
}

export async function order(id: string, ids: string[]): Promise<MeetingItem[]> {
  const s = need(id);
  const by = new Map(s.meeting.items.map((i) => [i.id, i]));
  const rest = s.meeting.items.filter((i) => !ids.includes(i.id));
  s.meeting = { ...s.meeting, items: [...ids.map((i) => by.get(i)).filter((x): x is MeetingItem => !!x), ...rest].map((i, p) => ({ ...i, position: p })) };
  return s.meeting.items;
}

export async function patchItem(id: string, itemId: string, patch: ItemPatch): Promise<MeetingItem> {
  const s = need(id);
  const items = s.meeting.items.map((i) => (i.id === itemId ? { ...i, ...patch } : i));
  s.meeting = { ...s.meeting, items };
  return items.find((i) => i.id === itemId)!;
}

export async function addAction(id: string, c: Capture, owner: Person | null): Promise<MeetingAction> {
  const s = need(id);
  const a: MeetingAction = {
    id: uid(), item_id: c.itemId, kind: c.kind, text: c.text.trim(), owner_id: owner?.id ?? null, owner_name: owner?.name ?? "", due_on: c.due_on || null,
    ticket_id: c.kind === "action" ? uid() : null, ticket_number: c.kind === "action" ? `#${1100 + s.actions.length}` : null, outcome: "open", outcome_reason: "",
  };
  s.actions = [...s.actions, a];
  return a;
}

export async function closeCarried(id: string, actionId: string, outcome: "done" | "late" | "dropped", reason: string): Promise<MeetingAction> {
  const s = need(id);
  s.carried = s.carried.map((c) => (c.id === actionId ? { ...c, state: outcome, reason } : c));
  const c = s.carried.find((x) => x.id === actionId)!;
  return { id: c.id, item_id: null, kind: "action", text: c.text, owner_id: null, owner_name: c.owner_name, due_on: c.due_on, ticket_id: c.ticket_id, ticket_number: c.ticket_number, outcome, outcome_reason: reason };
}

export async function summary(id: string): Promise<MeetingSummary> {
  const s = need(id);
  const m = s.meeting;
  const people = m.attendees.map((a) => String(a.name));
  const items = m.items.filter((i) => !i.hidden).map((i) => ({ title: i.title, notes: i.notes, spent_seconds: i.spent_seconds, planned_seconds: i.planned_seconds, over_time: i.planned_seconds > 0 && i.spent_seconds > i.planned_seconds }));
  const decisions = s.actions.filter((a) => a.kind === "decision").map((a) => a.text);
  const actions = s.actions.filter((a) => a.kind === "action").map((a) => ({ text: a.text, owner_name: a.owner_name, due_on: a.due_on, ticket_number: a.ticket_number }));
  const carried = s.carried.filter((c) => c.state === "done" || c.state === "dropped" || c.reason).map((c) => ({ text: c.text, owner_name: c.owner_name, state: c.state, reason: c.reason }));
  return {
    title: `Weekly review: ${m.scope_name}, week of ${m.week_start}`, attendees: people, items, decisions, actions, carried,
    text: "", sent_at: m.summary_sent_at, final: m.status === "closed",
  };
}

export async function send(id: string): Promise<{ sent: boolean; sent_at: string | null }> {
  const s = need(id);
  if (s.sent) return { sent: false, sent_at: s.meeting.summary_sent_at };
  s.sent = true;
  s.meeting = { ...s.meeting, summary_sent_at: new Date().toISOString() };
  return { sent: true, sent_at: s.meeting.summary_sent_at };
}

export const sampleToday = today;
