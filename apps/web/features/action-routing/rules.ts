/**
 * Routing rules (brief 200). Pure and deterministic; unit-tested in routing.test.ts. kind + fault code -> team (first
 * matching rule), then inside the team: the owner of the machine on the current shift, else the backup, else the team
 * lead. The reason is always returned so the ticket can show why it landed where it did.
 */
import type { Person } from "../tickets/types";
import type { MachineOwner, PlantShift, RouteInput, RouteResult, RoutingConfig, RoutingRule, RoutingSettings, Team, TargetRole } from "./types";

export const TEAM_IDS = { maintenance: "t-maintenance", controls: "t-controls", quality: "t-quality", rework: "t-rework", production: "t-production", engineering: "t-engineering" } as const;
export const DEFAULT_TEAM_NAMES: [string, string][] = [
  [TEAM_IDS.maintenance, "Maintenance"], [TEAM_IDS.controls, "Controls"], [TEAM_IDS.quality, "Quality"],
  [TEAM_IDS.rework, "Rework"], [TEAM_IDS.production, "Production"], [TEAM_IDS.engineering, "Engineering"],
];
export const defaultTeams = (): Team[] => DEFAULT_TEAM_NAMES.map(([id, name]) => ({ id, name, lead_id: null, member_ids: [] }));

export const DEFAULT_SHIFTS: PlantShift[] = [
  { id: "day", label: "day shift", start: "06:00", end: "14:00" },
  { id: "evening", label: "evening shift", start: "14:00", end: "22:00" },
  { id: "night", label: "night shift", start: "22:00", end: "06:00" },
];
export const DEFAULT_SETTINGS: RoutingSettings = { escalation_minutes: 30, channels: { email: false, sms: false, chat: false } };

const SRC = "Plant default; an admin can change it";
/** The rules a new plant starts with. Fault families are patterns on the code the machine reports. */
export const DEFAULT_RULES: RoutingRule[] = [
  { id: "r-hold", label: "quality hold", kinds: ["quality_hold"], fault_patterns: [], team_id: TEAM_IDS.quality, source: SRC },
  { id: "r-rework", label: "rework", kinds: ["rework"], fault_patterns: [], team_id: TEAM_IDS.rework, source: SRC },
  { id: "r-servo", label: "servo fault F-4xx", kinds: [], fault_patterns: ["F-4*", "SERVO*", "DRIVE*"], team_id: TEAM_IDS.controls, source: SRC },
  { id: "r-plc", label: "PLC or network fault", kinds: [], fault_patterns: ["PLC*", "COMM*", "NET*", "F-5*"], team_id: TEAM_IDS.controls, source: SRC },
  { id: "r-controls", label: "controls check", kinds: ["controls_check"], fault_patterns: [], team_id: TEAM_IDS.controls, source: SRC },
  { id: "r-reject", label: "reject rate or spec deviation", kinds: [], fault_patterns: ["REJECT*", "SPEC*", "QC*"], team_id: TEAM_IDS.quality, source: SRC },
  { id: "r-held", label: "parts on hold", kinds: [], fault_patterns: ["HOLD*"], team_id: TEAM_IDS.rework, source: SRC },
  { id: "r-mech", label: "mechanical fault", kinds: [], fault_patterns: ["MECH*", "JAM*", "F-1*", "F-2*", "F-3*"], team_id: TEAM_IDS.maintenance, source: SRC },
  { id: "r-improve", label: "improvement", kinds: ["improvement"], fault_patterns: [], team_id: TEAM_IDS.engineering, source: SRC },
  { id: "r-work", label: "work order", kinds: ["work_order"], fault_patterns: [], team_id: TEAM_IDS.maintenance, source: SRC },
];

/** `*` matches any tail, case ignored: "F-4*" matches "F-401". */
export function patternMatches(pattern: string, code: string): boolean {
  const p = pattern.trim().toLowerCase();
  const c = code.trim().toLowerCase();
  if (!p || !c) return false;
  return p.endsWith("*") ? c.startsWith(p.slice(0, -1)) : c === p;
}

/** First rule that matches: a rule with fault patterns needs a matching code; one with kinds needs that kind. A rule with both needs both. */
export function matchRule(rules: RoutingRule[], kind: string, faultCode: string | null): RoutingRule | null {
  for (const r of rules) {
    const hasKinds = r.kinds.length > 0;
    const hasPatterns = r.fault_patterns.length > 0;
    if (!hasKinds && !hasPatterns) continue;
    if (hasKinds && !(r.kinds as string[]).includes(kind)) continue;
    if (hasPatterns && !(faultCode && r.fault_patterns.some((p) => patternMatches(p, faultCode)))) continue;
    return r;
  }
  return null;
}

const mins = (hhmm: string): number => { const [h, m] = hhmm.split(":").map(Number); return (h || 0) * 60 + (m || 0); };

/** The shift a moment falls in (local time). A shift may cross midnight. Null when no shift covers it. */
export function shiftAt(shifts: PlantShift[], at: Date): PlantShift | null {
  const now = at.getHours() * 60 + at.getMinutes();
  for (const s of shifts) {
    const a = mins(s.start); const b = mins(s.end);
    if (a === b) return s; // a 24 hour shift
    if (a < b ? now >= a && now < b : now >= a || now < b) return s;
  }
  return null;
}

const first = (n: string) => n.split(" ")[0] || n;

export interface PickedPerson { person: Person | null; role: TargetRole | null; owner: MachineOwner | null }

/** Inside a team: the machine's owner on this shift, then its backup, then the team lead. Skips anyone off today or listed in `skip`. */
export function pickPerson(cfg: Pick<RoutingConfig, "owners" | "people" | "unavailable">, team: Team, machineId: string | null, shift: PlantShift | null, skip: string[] = []): PickedPerson {
  const byId = (id: string | null): Person | null => (id ? cfg.people.find((p) => p.id === id) ?? null : null);
  const out = (id: string | null) => !!id && !cfg.unavailable.includes(id) && !skip.includes(id) && !!byId(id);
  const mine = machineId ? cfg.owners.filter((o) => o.team_id === team.id && o.machine_id === machineId) : [];
  const entry = mine.find((o) => shift && o.shift_id === shift.id) ?? mine.find((o) => o.shift_id === "*") ?? null;
  if (entry && out(entry.owner_id)) return { person: byId(entry.owner_id), role: "owner", owner: entry };
  if (entry && out(entry.backup_id)) return { person: byId(entry.backup_id), role: "backup", owner: entry };
  if (out(team.lead_id)) return { person: byId(team.lead_id), role: "lead", owner: entry };
  return { person: null, role: null, owner: entry };
}

export function reasonText(team: Team, person: Person | null, role: TargetRole | null, machineName: string | null, shift: PlantShift | null, rule: RoutingRule | null): string {
  const where = [machineName, shift?.label].filter(Boolean).join(", ");
  let who: string;
  if (!person || !role) who = "nobody on duty yet";
  else if (role === "owner") who = `${first(person.name)} (owns ${where || "this machine"})`;
  else if (role === "backup") who = `${first(person.name)} (backup for ${where || "this machine"})`;
  else who = `${first(person.name)} (team lead)`;
  return `${team.name} · ${who} · rule: ${rule ? rule.label : "no rule matched, sent to the default team"}`;
}

/** The team a ticket goes to when no rule matches: Maintenance if it exists, else the first team. */
export function fallbackTeam(teams: Team[]): Team | null {
  return teams.find((t) => t.id === TEAM_IDS.maintenance) ?? teams[0] ?? null;
}

/** kind + machine + shift -> team -> person. Returns null only when the plant has no teams at all. */
export function routeTicket(input: RouteInput, cfg: RoutingConfig, skip: string[] = []): RouteResult | null {
  const rule = matchRule(cfg.rules, input.kind, input.fault_code);
  const team = (rule && cfg.teams.find((t) => t.id === rule.team_id)) || fallbackTeam(cfg.teams);
  if (!team) return null;
  const shift = shiftAt(cfg.shifts, input.at);
  const p = pickPerson(cfg, team, input.machine_id, shift, skip);
  return { team, rule: rule && team.id === rule.team_id ? rule : null, shift, person: p.person, role: p.role, reason: reasonText(team, p.person, p.role, input.machine_name, shift, rule && team.id === rule.team_id ? rule : null) };
}

/** Route to a named team (a hand-off), skipping the rule step. */
export function routeToTeam(teamId: string, input: RouteInput, cfg: RoutingConfig, why: string, skip: string[] = []): RouteResult | null {
  const team = cfg.teams.find((t) => t.id === teamId);
  if (!team) return null;
  const shift = shiftAt(cfg.shifts, input.at);
  const p = pickPerson(cfg, team, input.machine_id, shift, skip);
  const base = reasonText(team, p.person, p.role, input.machine_name, shift, null).replace(/rule: .*$/, "");
  return { team, rule: null, shift, person: p.person, role: p.role, reason: `${base}${why}` };
}

/** Admin edits: a rule needs a label, a team and at least one kind or pattern. */
export function checkRule(r: Pick<RoutingRule, "label" | "kinds" | "fault_patterns" | "team_id">, teams: Team[]): string | null {
  if (!r.label.trim()) return "Give the rule a name, for example “servo fault F-4xx”.";
  if (!teams.some((t) => t.id === r.team_id)) return "Pick the team this rule sends to.";
  if (!r.kinds.length && !r.fault_patterns.length) return "A rule needs a kind or at least one fault code pattern.";
  return null;
}

/** Remove a team: refused while a rule still sends to it. */
export function checkRemoveTeam(teamId: string, rules: RoutingRule[]): string | null {
  const n = rules.filter((r) => r.team_id === teamId).length;
  return n ? `${n} routing rule${n === 1 ? "" : "s"} still send to this team. Change or remove them first.` : null;
}
