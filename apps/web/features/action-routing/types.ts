/**
 * Routing types (brief 200). Role decides what you see; team decides what lands on you. Routing is deterministic:
 * kind + machine + shift -> team -> person, by fixed rules an admin can edit. No AI decides it.
 */
import type { Person, TicketKind } from "../tickets/types";

export type { Person };

export interface Team { id: string; name: string; lead_id: string | null; member_ids: string[] }

/** One shift of the plant day. `start` and `end` are HH:MM local time; a shift may run past midnight. */
export interface PlantShift { id: string; label: string; start: string; end: string }

/** First match wins. A rule names a kind and/or fault-code patterns ("F-4*", "SERVO*": `*` matches any tail). */
export interface RoutingRule {
  id: string;
  /** Shown in the reason: "servo fault F-4xx". */
  label: string;
  kinds: TicketKind[];
  fault_patterns: string[];
  team_id: string;
  /** Where the rule comes from (a plant standard or an admin's note). Shown to the admin, never invented. */
  source: string;
}

/** Who owns a machine on a shift in one team. `shift_id: "*"` means every shift. */
export interface MachineOwner { machine_id: string; team_id: string; shift_id: string; owner_id: string | null; backup_id: string | null }

export interface RoutingSettings {
  /** High or urgent items not accepted in this many minutes escalate: backup, then lead, then the line owner. */
  escalation_minutes: number;
  /** Channel switches. Anything beyond in-app is a preview until a channel is configured; the demo never sends. */
  channels: { email: boolean; sms: boolean; chat: boolean };
}

export interface RoutingConfig {
  teams: Team[];
  people: Person[];
  rules: RoutingRule[];
  owners: MachineOwner[];
  shifts: PlantShift[];
  settings: RoutingSettings;
  /** Person ids who are off today (leave, sick): routing skips them. */
  unavailable: string[];
  /** The line owner by line id, the last step of an escalation. */
  line_owners: Record<string, Person>;
}

export type TargetRole = "owner" | "backup" | "lead";

export interface RouteInput {
  kind: TicketKind;
  fault_code: string | null;
  machine_id: string | null;
  machine_name: string | null;
  line_id?: string | null;
  at: Date;
}

export interface RouteResult {
  team: Team;
  rule: RoutingRule | null;
  shift: PlantShift | null;
  person: Person | null;
  role: TargetRole | null;
  reason: string;
}

export interface Signoff {
  id: string;
  team_id: string;
  team_name: string;
  label: string;
  requested_at: string;
  requested_by: Person;
  done_at: string | null;
  done_by: Person | null;
}

export interface Escalation { level: number; at: string; to: Person | null; role: "backup" | "lead" | "line_owner" }

/** What routing knows about a ticket. Kept on the ticket (optional: older tickets have none). */
export interface TicketRouting {
  team_id: string;
  team_name: string;
  rule_id: string | null;
  /** "Controls · Ravi (owns Capper, night shift) · rule: servo fault F-4xx". */
  reason: string;
  routed_at: string;
  /** The shift it was routed in ("night"), for the workload view. */
  shift_id: string | null;
  /** When the person was asked; the escalation clock runs from here. */
  offered_at: string;
  /** Who it was first offered to; the escalation chain skips this person whoever holds it now. */
  origin: Person | null;
  target: Person | null;
  target_role: TargetRole | null;
  accepted_by: Person | null;
  accepted_at: string | null;
  /** People who handed it back: routing skips them for this item. */
  declined: string[];
  escalation_level: number;
  escalations: Escalation[];
  signoffs: Signoff[];
  /** The team that asked for a sign-off: the item goes back there once it is released. */
  return_to: { team_id: string; team_name: string } | null;
}
