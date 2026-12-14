/**
 * Teams, routing and links on the server (brief 203): the pure part. The plant's setup as the API stores it <-> the
 * `RoutingConfig` the screens edit, and the API calls a change needs. No network, no React, no storage (server-map.test.ts).
 */
import type { MachineOwner, PlantShift, RoutingConfig, RoutingRule, Team } from "../action-routing/types";
import type { Person, TicketKind } from "../tickets/types";
import type { AccessLink } from "./logic";

export interface ApiTeam { id: string; name: string; lead_id: string | null; lead_name: string | null; members: { user_id: string; name: string }[] }
export interface ApiRule { id: string; position?: number; label: string; kinds: TicketKind[]; fault_patterns: string[]; team_id: string; source: string }
export interface ApiOwner { machine_id: string; team_id: string; shift_id: string; owner_id: string | null; owner_name: string | null; backup_id: string | null; backup_name: string | null }
export interface ApiRouting {
  teams: ApiTeam[]; rules: ApiRule[]; owners: ApiOwner[];
  settings: { escalation_minutes: number; channels: { email: boolean; sms: boolean; chat: boolean }; shifts: PlantShift[]; unavailable: string[] };
}

export function configFromApi(a: ApiRouting, me: Person): RoutingConfig {
  const people = new Map<string, Person>([[me.id, me]]);
  const add = (id: string | null, name: string | null) => { if (id && name && !people.has(id)) people.set(id, { id, name }); };
  for (const t of a.teams) { add(t.lead_id, t.lead_name); t.members.forEach((m) => add(m.user_id, m.name)); }
  for (const o of a.owners) { add(o.owner_id, o.owner_name); add(o.backup_id, o.backup_name); }
  const teams: Team[] = a.teams.map((t) => ({ id: t.id, name: t.name, lead_id: t.lead_id, member_ids: t.members.map((m) => m.user_id) }));
  const rules: RoutingRule[] = a.rules.map((r) => ({ id: r.id, label: r.label, kinds: r.kinds, fault_patterns: r.fault_patterns, team_id: r.team_id, source: r.source }));
  const owners: MachineOwner[] = a.owners.map((o) => ({ machine_id: o.machine_id, team_id: o.team_id, shift_id: o.shift_id, owner_id: o.owner_id, backup_id: o.backup_id }));
  return {
    teams, people: [...people.values()], rules, owners, shifts: a.settings.shifts, unavailable: a.settings.unavailable ?? [],
    settings: { escalation_minutes: a.settings.escalation_minutes, channels: a.settings.channels }, line_owners: {},
  };
}

export type Step =
  | { kind: "team-create"; client_id: string; body: { name: string; lead: { user_id: string; name: string } | null; members: { user_id: string; name: string }[] } }
  | { kind: "team-update"; id: string; body: { name: string; lead: { user_id: string; name: string } | null; members: { user_id: string; name: string }[] } }
  | { kind: "team-delete"; id: string }
  | { kind: "rules"; rules: { label: string; kinds: TicketKind[]; fault_patterns: string[]; team_id: string; source: string }[] }
  | { kind: "owner"; body: { machine_id: string; team_id: string; shift_id: string; owner: { user_id: string; name: string } | null; backup: { user_id: string; name: string } | null } }
  | { kind: "settings"; body: { escalation_minutes: number; channels: { email: boolean; sms: boolean; chat: boolean }; shifts: PlantShift[]; unavailable: string[] } };

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** What has to be saved so the server matches `next`. Teams first (rules point at them), then rules, owners, settings. */
export function stepsFor(prev: RoutingConfig, next: RoutingConfig): Step[] {
  const name = (id: string | null): string => next.people.find((p) => p.id === id)?.name ?? prev.people.find((p) => p.id === id)?.name ?? "Unknown";
  const person = (id: string) => ({ user_id: id, name: name(id) });
  const teamBody = (t: Team) => ({
    name: t.name, lead: t.lead_id ? person(t.lead_id) : null, members: [...new Set(t.member_ids.filter((m) => m !== t.lead_id))].map(person),
  });
  const steps: Step[] = [];
  const before = new Map(prev.teams.map((t) => [t.id, t]));
  for (const t of next.teams) {
    const old = before.get(t.id);
    if (!old) steps.push({ kind: "team-create", client_id: t.id, body: teamBody(t) });
    else if (!same(teamBody(old), teamBody(t))) steps.push({ kind: "team-update", id: t.id, body: teamBody(t) });
  }
  const keep = new Set(next.teams.map((t) => t.id));
  // Rules first would still point at a team about to go: save them before the delete.
  const ruleShape = (r: RoutingRule) => ({ label: r.label, kinds: r.kinds, fault_patterns: r.fault_patterns, team_id: r.team_id, source: r.source });
  if (!same(prev.rules.map(ruleShape), next.rules.map(ruleShape))) {
    steps.push({ kind: "rules", rules: next.rules.map((r) => ({ label: r.label, kinds: r.kinds, fault_patterns: r.fault_patterns, team_id: r.team_id, source: r.source })) });
  }
  for (const t of prev.teams) if (!keep.has(t.id)) steps.push({ kind: "team-delete", id: t.id });
  const had = new Map(prev.owners.map((o) => [`${o.machine_id}|${o.team_id}|${o.shift_id}`, o]));
  for (const o of next.owners) {
    const old = had.get(`${o.machine_id}|${o.team_id}|${o.shift_id}`);
    if (!old || old.owner_id !== o.owner_id || old.backup_id !== o.backup_id) {
      steps.push({ kind: "owner", body: { machine_id: o.machine_id, team_id: o.team_id, shift_id: o.shift_id, owner: o.owner_id ? person(o.owner_id) : null, backup: o.backup_id ? person(o.backup_id) : null } });
    }
  }
  const s = (c: RoutingConfig) => ({ escalation_minutes: c.settings.escalation_minutes, channels: c.settings.channels, shifts: c.shifts, unavailable: c.unavailable });
  if (!same(s(prev), s(next))) steps.push({ kind: "settings", body: s(next) });
  return steps;
}

/** A rule that names a team made a moment ago uses the id the server gave it. */
export function mapTeamIds<T extends { team_id: string }>(rules: T[], ids: Map<string, string>): T[] {
  return rules.map((r) => (ids.has(r.team_id) ? { ...r, team_id: ids.get(r.team_id)! } : r));
}

/* ---------- links ---------- */

export interface ApiLink { id: string; kind: "board" | "guest"; ticket_id: string | null; label: string; created_at: string | null; expires_at: string | null; token?: string | null; path?: string | null }

/** A link as the settings screen lists it. Only a link just made has its token (the server keeps a hash); the rest are named by id. */
export const linkFromApi = (l: ApiLink, by = ""): AccessLink => ({
  token: l.token ?? l.id, id: l.id, kind: l.kind, ticket_id: l.ticket_id, label: l.label, created_at: l.created_at ?? "", created_by: by, expires_at: l.expires_at, revoked_at: null,
});

/** The public board's rows grouped by team name, in the order the server sent them. */
export interface BoardItem { id: string; number: number; title: string; priority: "urgent" | "high" | "normal" | "low"; status: string; team: string | null; machine: string | null; assignees: string }
export function groupBoard(items: BoardItem[]): { team: string; items: BoardItem[]; unassigned: number }[] {
  const out = new Map<string, BoardItem[]>();
  for (const i of items) out.set(i.team ?? "No team yet", [...(out.get(i.team ?? "No team yet") ?? []), i]);
  return [...out].map(([team, list]) => ({ team, items: list, unassigned: list.filter((i) => !i.assignees).length }));
}
