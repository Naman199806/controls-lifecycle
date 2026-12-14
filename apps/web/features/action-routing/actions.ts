/**
 * What people do with a routed item (brief 200): take, accept, hand back, reassign, escalate, hand off to another team,
 * release a sign-off. Pure functions on a ticket; each one records who and when in the ticket's own history, so there
 * is no second timeline. Rule breaks throw `RoutingError` with a stable code.
 */
import { applyChange } from "../tickets/logic";
import type { Activity, EntryType, Person, Ticket } from "../tickets/types";
import { nextEscalation, type EscalationStep } from "./escalation";
import { routeTicket, routeToTeam } from "./rules";
import type { RouteResult, RoutingConfig, Signoff, Team, TicketRouting } from "./types";

export class RoutingError extends Error {
  constructor(public code: string, message: string) { super(message); this.name = "RoutingError"; }
}

export interface Ctx { by: Person; at: Date; cfg: RoutingConfig; newId: () => string; admin?: boolean }

const iso = (c: Ctx) => c.at.toISOString();
const teamOf = (cfg: RoutingConfig, id: string): Team | undefined => cfg.teams.find((t) => t.id === id);
export const isMember = (team: Team | undefined, p: Pick<Person, "id">) => !!team && (team.member_ids.includes(p.id) || team.lead_id === p.id);
export const isLead = (team: Team | undefined, p: Pick<Person, "id">) => !!team && team.lead_id === p.id;
/** Leads assign inside their team; admins may always. */
export const canAssign = (team: Team | undefined, p: Pick<Person, "id">, admin = false) => admin || isLead(team, p);

function entry(c: Ctx, text: string, type: EntryType, note: string | null = null): Activity {
  return { id: c.newId(), at: iso(c), by: c.by, type, text, note };
}
function log(t: Ticket, c: Ctx, text: string, type: EntryType = "system", note: string | null = null): Ticket {
  return { ...t, updated_at: iso(c), activity: [...t.activity, entry(c, text, type, note)] };
}
const need = (t: Ticket): TicketRouting => {
  if (!t.routing) throw new RoutingError("ROUTING_NOT_ROUTED", "This ticket has not been routed to a team yet.");
  return t.routing;
};

/** Give the ticket to a person (or nobody) with the ticket rules, so status and history stay consistent. */
function setAssignee(t: Ticket, p: Person | null, c: Ctx): Ticket {
  const same = p ? t.assignees.length === 1 && t.assignees[0].id === p.id : t.assignees.length === 0;
  return same ? t : applyChange(t, { kind: "assignees", to: p ? [p] : [] }, c.by, iso(c), c.newId());
}

function fromRoute(res: RouteResult, c: Ctx, prev: Partial<TicketRouting> = {}): TicketRouting {
  return {
    team_id: res.team.id, team_name: res.team.name, rule_id: res.rule?.id ?? null, reason: res.reason,
    routed_at: iso(c), shift_id: res.shift?.id ?? null, offered_at: iso(c), origin: res.person, target: res.person, target_role: res.role,
    accepted_by: null, accepted_at: null, declined: [], escalation_level: 0, escalations: [],
    signoffs: prev.signoffs ?? [], return_to: prev.return_to ?? null,
  };
}

function place(t: Ticket, res: RouteResult, c: Ctx, routing: TicketRouting, text: string): Ticket {
  let next: Ticket = { ...t, team: res.team.name, routing };
  next = setAssignee(next, res.person, c);
  return log({ ...next, routing }, c, text, "assign", res.reason);
}

/** A new ticket lands on a team and person. A quality hold also needs Quality to release it before it can close. */
export function routeNew(t: Ticket, c: Ctx): Ticket {
  const res = routeTicket({ kind: t.kind, fault_code: t.fault_code, machine_id: t.machine_id, machine_name: t.machine_name, line_id: t.line_id, at: c.at }, c.cfg);
  if (!res) return t;
  const signoffs: Signoff[] = t.kind === "quality_hold" ? [requestSignoffRecord(res.team, "Quality release of the held parts", c)] : [];
  return place(t, res, c, fromRoute(res, c, { signoffs }), `Routed to ${res.team.name}`);
}

function requestSignoffRecord(team: Team, label: string, c: Ctx): Signoff {
  return { id: c.newId(), team_id: team.id, team_name: team.name, label, requested_at: iso(c), requested_by: c.by, done_at: null, done_by: null };
}

/** A team member takes an unaccepted item. Anyone on the team may; others may not. */
export function take(t: Ticket, c: Ctx): Ticket {
  const r = need(t);
  if (r.accepted_at && t.assignees.length && t.assignees[0].id !== c.by.id) throw new RoutingError("ROUTING_ALREADY_ACCEPTED", `${r.accepted_by?.name ?? "Someone"} has already accepted it. Ask a lead to reassign it.`);
  if (!c.admin && !isMember(teamOf(c.cfg, r.team_id), c.by)) throw new RoutingError("ROUTING_NOT_ON_TEAM", `Only ${r.team_name} can take this item.`);
  const next = setAssignee(t, c.by, c);
  return log({ ...next, routing: { ...r, target: c.by, accepted_by: c.by, accepted_at: iso(c) } }, c, `${c.by.name} took it for ${r.team_name}`, "assign");
}

/** The person it was offered to accepts. (Anyone else on the team uses `take`.) */
export function accept(t: Ticket, c: Ctx): Ticket {
  const r = need(t);
  if (r.accepted_at) return t;
  const holder = t.assignees[0];
  if (holder && holder.id !== c.by.id) throw new RoutingError("ROUTING_NOT_YOURS", `It was offered to ${holder.name}. Use Take to take it over.`);
  return take(t, c);
}

/** Hand back with a reason (required): it returns to the team queue and routing offers it to the next person. */
export function handBack(t: Ticket, reason: string, c: Ctx): Ticket {
  const r = need(t);
  const why = reason.trim();
  if (!why) throw new RoutingError("ROUTING_REASON_REQUIRED", "Say why you are handing it back.");
  const holder = t.assignees[0];
  const team = teamOf(c.cfg, r.team_id);
  if (!holder || (holder.id !== c.by.id && !canAssign(team, c.by, c.admin))) throw new RoutingError("ROUTING_NOT_YOURS", "Only the person holding it, or a lead, can hand it back.");
  const declined = [...new Set([...r.declined, holder.id])];
  const res = routeToTeam(r.team_id, { kind: t.kind, fault_code: t.fault_code, machine_id: t.machine_id, machine_name: t.machine_name, at: c.at }, c.cfg, `handed back by ${holder.name}`, declined);
  if (!res) throw new RoutingError("ROUTING_TEAM_MISSING", "That team no longer exists.");
  const next = setAssignee(t, res.person, c);
  const routing: TicketRouting = { ...r, reason: res.reason, origin: res.person, target: res.person, target_role: res.role, accepted_by: null, accepted_at: null, offered_at: iso(c), declined, escalation_level: 0 };
  return log({ ...next, routing }, c, `${holder.name} handed it back`, "assign", `Reason: ${why}`);
}

/** A lead (or admin) gives it to someone on the team, with a reason. */
export function reassign(t: Ticket, to: Person, reason: string, c: Ctx): Ticket {
  const r = need(t);
  const team = teamOf(c.cfg, r.team_id);
  if (!canAssign(team, c.by, c.admin)) throw new RoutingError("ROUTING_LEAD_ONLY", `Only the ${r.team_name} lead can assign this.`);
  if (!reason.trim()) throw new RoutingError("ROUTING_REASON_REQUIRED", "Say why you are reassigning it.");
  if (!isMember(team, to)) throw new RoutingError("ROUTING_NOT_ON_TEAM", `${to.name} is not on ${r.team_name}.`);
  const from = t.assignees[0];
  const next = setAssignee(t, to, c);
  const routing: TicketRouting = { ...r, origin: to, target: to, target_role: null, accepted_by: null, accepted_at: null, offered_at: iso(c), escalation_level: 0, reason: `${r.team_name} · ${to.name.split(" ")[0]} (assigned by ${c.by.name.split(" ")[0]})` };
  return log({ ...next, routing }, c, from ? `${c.by.name} reassigned it from ${from.name} to ${to.name}` : `${c.by.name} assigned it to ${to.name}`, "assign", `Reason: ${reason.trim()}`);
}

/** Apply the escalation that is due (if any). Returns the ticket and the step so the caller can tell the person. */
export function escalate(t: Ticket, c: Ctx): { ticket: Ticket; step: EscalationStep | null } {
  const step = nextEscalation(t, c.cfg, c.at);
  if (!step || !t.routing) return { ticket: t, step: null };
  const r = t.routing;
  const label = step.role === "line_owner" ? "the line owner" : `the ${step.role}`;
  const asked = { ...c, by: { id: "system", name: "Racklore" } };
  const next = setAssignee(t, step.to, asked);
  const routing: TicketRouting = {
    ...r, target: step.to, escalation_level: step.level,
    escalations: [...r.escalations, { level: step.level, at: iso(c), to: step.to, role: step.role }],
    reason: `${r.reason} · escalated to ${label}: ${step.to.name.split(" ")[0]}`,
  };
  return { ticket: log({ ...next, routing }, asked, `Not accepted in ${c.cfg.settings.escalation_minutes * step.level} minutes: escalated to ${label}, ${step.to.name}`, "system"), step };
}

export interface HandOff { team_id: string; mode: "signoff" | "send"; label?: string; note?: string }

/** "Needs Quality sign-off" or "Send to Rework": the item moves to that team's queue with its history; a sign-off must be released before it can close. */
export function handOff(t: Ticket, h: HandOff, c: Ctx): Ticket {
  const r = need(t);
  const to = teamOf(c.cfg, h.team_id);
  if (!to) throw new RoutingError("ROUTING_TEAM_MISSING", "That team does not exist.");
  if (to.id === r.team_id) throw new RoutingError("ROUTING_SAME_TEAM", `It is already with ${to.name}.`);
  const res = routeToTeam(to.id, { kind: t.kind, fault_code: t.fault_code, machine_id: t.machine_id, machine_name: t.machine_name, at: c.at }, c.cfg,
    h.mode === "signoff" ? `sign-off asked by ${r.team_name}` : `sent by ${r.team_name}`);
  if (!res) throw new RoutingError("ROUTING_TEAM_MISSING", "That team does not exist.");
  const signoffs = h.mode === "signoff" ? [...r.signoffs, requestSignoffRecord(to, h.label?.trim() || `${to.name} sign-off`, c)] : r.signoffs;
  const return_to = h.mode === "signoff" ? r.return_to ?? { team_id: r.team_id, team_name: r.team_name } : r.return_to;
  const routing: TicketRouting = { ...fromRoute(res, c, { signoffs, return_to }), declined: [] };
  const text = h.mode === "signoff" ? `Needs ${to.name} sign-off: ${h.label?.trim() || `${to.name} sign-off`}` : `Sent to ${to.name}`;
  const moved = place(t, res, c, routing, text);
  return h.note?.trim() ? log(moved, c, "Note for " + to.name, "comment", h.note.trim()) : moved;
}

/** A member of the signing team releases it. When the sign-off came from another team the item goes back there. */
export function releaseSignoff(t: Ticket, signoffId: string, c: Ctx): Ticket {
  const r = need(t);
  const so = r.signoffs.find((s) => s.id === signoffId);
  if (!so) throw new RoutingError("ROUTING_SIGNOFF_UNKNOWN", "That sign-off does not exist.");
  if (so.done_at) return t;
  if (!c.admin && !isMember(teamOf(c.cfg, so.team_id), c.by)) throw new RoutingError("ROUTING_SIGNOFF_TEAM_ONLY", `Only ${so.team_name} can release this.`);
  const signoffs = r.signoffs.map((s) => (s.id === signoffId ? { ...s, done_at: iso(c), done_by: c.by } : s));
  let next = log({ ...t, routing: { ...r, signoffs } }, c, `${so.team_name} released: ${so.label}`, "system");
  const stillOpen = signoffs.some((s) => !s.done_at && s.team_id === r.team_id);
  if (r.return_to && !stillOpen) {
    const res = routeToTeam(r.return_to.team_id, { kind: t.kind, fault_code: t.fault_code, machine_id: t.machine_id, machine_name: t.machine_name, at: c.at }, c.cfg, `back after ${so.team_name} sign-off`);
    if (res) next = place(next, res, c, fromRoute(res, c, { signoffs, return_to: null }), `Back with ${res.team.name} after the sign-off`);
  }
  return next;
}

export const pendingSignoffs = (t: Pick<Ticket, "routing">): Signoff[] => (t.routing?.signoffs ?? []).filter((s) => !s.done_at);
export const canClose = (t: Pick<Ticket, "routing">): boolean => pendingSignoffs(t).length === 0;

/**
 * Attach routing to a ticket that already exists (demo seed, tickets made before routing) without moving anyone: the team
 * comes from the rules, the holder, if any, counts as having accepted it when it was made.
 */
export function attachRouting(t: Ticket, c: Ctx): Ticket {
  if (t.routing) return t;
  const res = routeTicket({ kind: t.kind, fault_code: t.fault_code, machine_id: t.machine_id, machine_name: t.machine_name, line_id: t.line_id, at: new Date(t.created_at) }, c.cfg);
  if (!res) return t;
  const holder = t.assignees[0] ?? null;
  const signoffs: Signoff[] = t.kind === "quality_hold" ? [{ ...requestSignoffRecord(res.team, "Quality release of the held parts", c), requested_at: t.created_at, requested_by: t.created_by }] : [];
  const base = fromRoute(res, c, { signoffs });
  return { ...t, team: res.team.name, routing: { ...base, routed_at: t.created_at, offered_at: t.created_at, target: holder ?? res.person, accepted_by: holder, accepted_at: holder ? t.created_at : null } };
}
