/**
 * Escalation (brief 200). A high or urgent item nobody accepted within the plant's window (30 minutes by default) goes to
 * the backup, then the team lead, then the line owner, one step per window. Pure: the caller passes the time.
 */
import type { Person, Ticket } from "../tickets/types";
import { shiftAt } from "./rules";
import type { Escalation, RoutingConfig, TicketRouting } from "./types";

export const ESCALATING_PRIORITIES = ["urgent", "high"];

export interface EscalationStep { level: number; role: Escalation["role"]; to: Person }

/** Who it climbs to, in order, without repeats and without the person it is already with. */
export function escalationChain(t: Pick<Ticket, "machine_id" | "line_id">, r: TicketRouting, cfg: RoutingConfig, at: Date): { role: Escalation["role"]; to: Person }[] {
  const team = cfg.teams.find((x) => x.id === r.team_id);
  const out: { role: Escalation["role"]; to: Person }[] = [];
  const seen = new Set<string>(r.origin ? [r.origin.id] : r.target ? [r.target.id] : []);
  const add = (role: Escalation["role"], p: Person | null | undefined) => {
    if (!p || seen.has(p.id) || cfg.unavailable.includes(p.id)) return;
    seen.add(p.id);
    out.push({ role, to: p });
  };
  if (team) {
    const shift = shiftAt(cfg.shifts, at);
    const mine = t.machine_id ? cfg.owners.filter((o) => o.team_id === team.id && o.machine_id === t.machine_id) : [];
    const entry = mine.find((o) => shift && o.shift_id === shift.id) ?? mine.find((o) => o.shift_id === "*");
    add("backup", entry?.backup_id ? cfg.people.find((p) => p.id === entry.backup_id) : null);
    add("lead", team.lead_id ? cfg.people.find((p) => p.id === team.lead_id) : null);
  }
  add("line_owner", t.line_id ? cfg.line_owners[t.line_id] : null);
  return out;
}

/** The next escalation that is due now, or null. Accepted, closed or low priority items never escalate. */
export function nextEscalation(t: Ticket, cfg: RoutingConfig, now: Date): EscalationStep | null {
  const r = t.routing;
  if (!r || r.accepted_at) return null;
  if (t.status === "done" || t.status === "verified") return null;
  if (!ESCALATING_PRIORITIES.includes(t.priority)) return null;
  const window = Math.max(1, cfg.settings.escalation_minutes) * 60_000;
  const waited = now.getTime() - new Date(r.offered_at).getTime();
  const chain = escalationChain(t, r, cfg, now);
  const due = Math.min(Math.floor(waited / window), chain.length);
  if (due <= r.escalation_level) return null;
  const step = chain[due - 1];
  return step ? { level: due, role: step.role, to: step.to } : null;
}

/** Minutes until the next escalation (0 when due), or null when this item never escalates. For the queue's countdown. */
export function minutesToEscalation(t: Ticket, cfg: RoutingConfig, now: Date): number | null {
  const r = t.routing;
  if (!r || r.accepted_at || !ESCALATING_PRIORITIES.includes(t.priority) || t.status === "done" || t.status === "verified") return null;
  const window = cfg.settings.escalation_minutes * 60_000;
  const next = new Date(r.offered_at).getTime() + (r.escalation_level + 1) * window;
  return Math.max(0, Math.ceil((next - now.getTime()) / 60_000));
}
