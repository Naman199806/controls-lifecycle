/**
 * Pure rules for the team views (brief 200), unit-tested in logic.test.ts: the queue order, workload and rebalancing,
 * the shift board, digests, notification channels, and board / guest link tokens. No React, no storage.
 */
import { ESCALATING_PRIORITIES } from "../action-routing/escalation";
import type { RoutingConfig, RoutingSettings, Team } from "../action-routing/types";
import { isClosed, isOverdue } from "../tickets/logic";
import type { Person, Priority, Ticket } from "../tickets/types";

const RANK: Record<Priority, number> = { urgent: 0, high: 1, normal: 2, low: 3 };

/** The team an item is with. Tickets made before routing existed fall back to their team text. */
export function teamIdOf(t: Ticket, teams: Team[]): string | null {
  if (t.routing) return t.routing.team_id;
  const name = t.team.trim().toLowerCase();
  return name ? teams.find((x) => x.name.toLowerCase() === name)?.id ?? null : null;
}

export type QueueState = "unassigned" | "offered" | "accepted";
/** Unassigned: nobody holds it. Offered: routed to a person who has not accepted. Accepted: someone has it. */
export function queueState(t: Ticket): QueueState {
  if (!t.assignees.length) return "unassigned";
  return !t.routing || t.routing.accepted_at ? "accepted" : "offered";
}

const STATE_RANK: Record<QueueState, number> = { unassigned: 0, offered: 1, accepted: 2 };

/** One team's open items: unassigned first, then by priority, then due date (none last), then oldest first. */
export function teamQueue(tickets: Ticket[], team: Pick<Team, "id">, teams: Team[]): Ticket[] {
  return tickets
    .filter((t) => !isClosed(t) && teamIdOf(t, teams) === team.id)
    .sort((a, b) =>
      STATE_RANK[queueState(a)] - STATE_RANK[queueState(b)]
      || RANK[a.priority] - RANK[b.priority]
      || (a.due_on ?? "9999-99-99").localeCompare(b.due_on ?? "9999-99-99")
      || a.created_at.localeCompare(b.created_at));
}

export const isMine = (t: Ticket, me: Pick<Person, "id">) => t.assignees.some((a) => a.id === me.id);

/** My work on a phone: what I hold, then what is offered to my teams and nobody holds, urgent first. */
export function myTeamWork(tickets: Ticket[], me: Pick<Person, "id">, teams: Team[], today: string): { mine: Ticket[]; open: Ticket[] } {
  const myTeams = new Set(teams.filter((x) => x.member_ids.includes(me.id) || x.lead_id === me.id).map((x) => x.id));
  const order = (a: Ticket, b: Ticket) => RANK[a.priority] - RANK[b.priority] || Number(isOverdue(b, today)) - Number(isOverdue(a, today)) || (a.due_on ?? "9999").localeCompare(b.due_on ?? "9999");
  const live = tickets.filter((t) => !isClosed(t));
  return {
    mine: live.filter((t) => isMine(t, me)).sort(order),
    open: live.filter((t) => !t.assignees.length && myTeams.has(teamIdOf(t, teams) ?? "")).sort(order),
  };
}

/* ---------- workload ---------- */

export interface WorkRow { team_id: string; team_name: string; shift_id: string; person: Person | null; open: number; overdue: number; high: number }

/** Open items per team, shift and person (unassigned items count against nobody). A shift is where the item was routed. */
export function workload(tickets: Ticket[], cfg: Pick<RoutingConfig, "teams">, today: string): WorkRow[] {
  const rows = new Map<string, WorkRow>();
  for (const t of tickets) {
    if (isClosed(t)) continue;
    const teamId = teamIdOf(t, cfg.teams);
    const team = cfg.teams.find((x) => x.id === teamId);
    if (!team) continue;
    const shift = t.routing?.shift_id ?? "*";
    const people: (Person | null)[] = t.assignees.length ? t.assignees : [null];
    for (const p of people) {
      const key = `${team.id}|${shift}|${p?.id ?? ""}`;
      const row = rows.get(key) ?? { team_id: team.id, team_name: team.name, shift_id: shift, person: p, open: 0, overdue: 0, high: 0 };
      row.open += 1;
      if (isOverdue(t, today)) row.overdue += 1;
      if (ESCALATING_PRIORITIES.includes(t.priority)) row.high += 1;
      rows.set(key, row);
    }
  }
  return [...rows.values()].sort((a, b) => a.team_name.localeCompare(b.team_name) || a.shift_id.localeCompare(b.shift_id) || b.open - a.open);
}

export interface Move { ticket: Ticket; from: Person; to: Person }

/**
 * A suggestion for a manager to rebalance one team: move the least urgent open items of the busiest member to the least
 * busy member until they are within one item of each other. Only members who are not off today. Suggests; a person applies.
 */
export function rebalance(tickets: Ticket[], team: Team, cfg: Pick<RoutingConfig, "people" | "unavailable" | "teams">, limit = 5): Move[] {
  const members = [...new Set([...team.member_ids, ...(team.lead_id ? [team.lead_id] : [])])]
    .filter((id) => !cfg.unavailable.includes(id)).map((id) => cfg.people.find((p) => p.id === id)).filter((p): p is Person => !!p);
  if (members.length < 2) return [];
  const mine = tickets.filter((t) => !isClosed(t) && teamIdOf(t, cfg.teams) === team.id);
  const held = new Map<string, Ticket[]>(members.map((m) => [m.id, mine.filter((t) => t.assignees.length === 1 && t.assignees[0].id === m.id)]));
  const moves: Move[] = [];
  while (moves.length < limit) {
    const sorted = [...members].sort((a, b) => held.get(b.id)!.length - held.get(a.id)!.length);
    const busy = sorted[0]; const free = sorted[sorted.length - 1];
    if (held.get(busy.id)!.length - held.get(free.id)!.length <= 1) break;
    const pool = held.get(busy.id)!.filter((t) => t.status !== "in_progress").sort((a, b) => RANK[b.priority] - RANK[a.priority]);
    const pick = pool[0];
    if (!pick) break;
    held.set(busy.id, held.get(busy.id)!.filter((t) => t.id !== pick.id));
    held.get(free.id)!.push(pick);
    moves.push({ ticket: pick, from: busy, to: free });
  }
  return moves;
}

/* ---------- board and digest ---------- */

export interface BoardTeam { team: Team; items: Ticket[]; unassigned: number; overdue: number }

/** The shift board: open items by team, nothing hidden but restricted tickets (a TV in the hall is not a place for them). */
export function boardGroups(tickets: Ticket[], cfg: Pick<RoutingConfig, "teams">, today: string): BoardTeam[] {
  const open = tickets.filter((t) => !isClosed(t) && !t.restricted);
  return cfg.teams.map((team) => {
    const items = teamQueue(open, team, cfg.teams);
    return { team, items, unassigned: items.filter((t) => queueState(t) === "unassigned").length, overdue: items.filter((t) => isOverdue(t, today)).length };
  });
}

export interface Digest { subject: string; lines: string[]; count: number }

/** The daily or per-shift digest of one team: counts, then the top items. The same text goes to every channel. */
export function digestFor(tickets: Ticket[], team: Team, teams: Team[], today: string, label: string): Digest {
  const q = teamQueue(tickets.filter((t) => !t.restricted), team, teams);
  const unassigned = q.filter((t) => queueState(t) === "unassigned").length;
  const overdue = q.filter((t) => isOverdue(t, today)).length;
  const escalated = q.filter((t) => (t.routing?.escalation_level ?? 0) > 0).length;
  const lines = [
    `${team.name}: ${q.length} open, ${unassigned} unassigned, ${overdue} overdue, ${escalated} escalated.`,
    ...q.slice(0, 10).map((t) => `${t.number} ${t.title}${t.machine_name ? ` (${t.machine_name})` : ""} · ${t.priority}${t.assignees.length ? ` · ${t.assignees.map((a) => a.name).join(", ")}` : " · unassigned"}`),
  ];
  if (q.length > 10) lines.push(`…and ${q.length - 10} more.`);
  return { subject: `${team.name} digest · ${label}`, lines, count: q.length };
}

/* ---------- notification channels ---------- */

export type Channel = "in_app" | "email" | "sms" | "chat";
export const CHANNEL_LABEL: Record<Channel, string> = { in_app: "In the app", email: "Email", sms: "Text message", chat: "Microsoft Teams or Slack" };

/** In-app always. Email, text and chat only when the plant switched the channel on AND a channel is configured; the demo never sends. */
export function channelState(ch: Channel, settings: Pick<RoutingSettings, "channels">, configured: Partial<Record<Channel, boolean>>, demo: boolean): "sends" | "preview" | "off" {
  if (ch === "in_app") return "sends";
  const on = ch === "email" ? settings.channels.email : ch === "sms" ? settings.channels.sms : settings.channels.chat;
  if (!on) return "off";
  return !demo && configured[ch] ? "sends" : "preview";
}

/* ---------- board and guest links ---------- */

export interface AccessLink { token: string; /** Signed in: the server's id for the link, used to switch it off. */ id?: string; kind: "board" | "guest"; ticket_id: string | null; label: string; created_at: string; created_by: string; expires_at: string | null; revoked_at: string | null }
export type LinkState = "ok" | "expired" | "revoked" | "unknown";

export function linkState(l: AccessLink | null | undefined, now: Date): LinkState {
  if (!l) return "unknown";
  if (l.revoked_at) return "revoked";
  if (l.expires_at && new Date(l.expires_at).getTime() <= now.getTime()) return "expired";
  return "ok";
}

export const GUEST_DAYS = [1, 3, 7, 14] as const;
export const MAX_GUEST_DAYS = 14;

export function guestExpiry(now: Date, days: number): string {
  const d = Math.min(Math.max(1, Math.round(days)), MAX_GUEST_DAYS);
  return new Date(now.getTime() + d * 86_400_000).toISOString();
}

/** A restricted ticket is never shared by link. */
export function canShareWithGuest(t: Pick<Ticket, "restricted">): boolean { return !t.restricted; }

/** What an outside tech sees: the problem and the comments, never the owner's details, followers or internal links. */
export function guestView(t: Ticket) {
  return {
    number: t.number, title: t.title, description: t.description, status: t.status, priority: t.priority, machine: t.machine_name, line: t.line_name,
    fault_code: t.fault_code,
    comments: t.activity.filter((a) => a.type === "comment" && !a.struck_at).map((a) => ({ id: a.id, at: a.at, by: a.by.name, text: a.note ?? "" })),
  };
}

export function newToken(random: (n: number) => Uint8Array): string {
  return Array.from(random(18), (b) => b.toString(16).padStart(2, "0")).join("");
}

export const scanPath = (machineId: string) => `/tickets/scan/${encodeURIComponent(machineId)}`;
export const boardPath = (token: string) => `/tickets/board/${encodeURIComponent(token)}`;
export const guestPath = (token: string) => `/tickets/guest/${encodeURIComponent(token)}`;

/** Open items at one machine, for the QR page. Restricted tickets stay out unless the viewer may open them. */
export function machineOpenItems(tickets: Ticket[], machineId: string): Ticket[] {
  return tickets.filter((t) => t.machine_id === machineId && !isClosed(t)).sort((a, b) => RANK[a.priority] - RANK[b.priority] || a.created_at.localeCompare(b.created_at));
}

/** A person's CMMS ticket number goes in as a link note only: Racklore never writes to the CMMS. */
export function cmmsRef(raw: string): string | null {
  const v = raw.trim();
  return /^[A-Za-z0-9._\-\/]{1,40}$/.test(v) ? v : null;
}
