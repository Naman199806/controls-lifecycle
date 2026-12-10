/** GET /lines/{id}/adoption (services/api/src/api/routes/adoption.py, brief 148). Hand-mirrored until
 *  contracts/openapi.json carries it (the router is mounted by the lead; see PR integration notes). */

export type AdoptionView = "team" | "coaching";

export interface AdoptionGroup {
  key: string;
  stops: number;
  handled: number;
  share: number | null;
  uses: number;
  median_minutes: number | null;
}

export interface AdoptionStop {
  id: string;
  started_at: string;
  ended_at: string | null;
  machine_id: string | null;
  shift: string | null;
  day: string;
  handled: boolean;
  first_use_at: string | null;
  minutes_to_first_use: number | null;
  channels: string[];
}

export interface AdoptionChannel { channel: string; label: string; uses: number; failures: number; people: number }
export interface AdoptionRole { role: string; members: number; active: number; uses: number }
export interface AdoptionKind { kind: string; label: string; uses: number }

export interface AdoptionPerson {
  display_name: string;
  role: string;
  uses: number;
  stops_helped: number;
  last_used_at: string | null;
  channels: string[];
}

export interface AdoptionTry { key: string; label: string }

export interface AdoptionNudge {
  rule: "shift_no_use" | "never_used" | "channel_failing" | string;
  audience: "team" | "coach";
  title: string;
  detail: string;
  try_this: AdoptionTry[];
  refs: string[];
  source: string;
}

export interface LineAdoption {
  line_id: string;
  view: AdoptionView;
  coaching_available: boolean;
  days: number;
  start: string;
  end: string;
  handled: { stops: number; handled: number; share: number | null; handled_ids: string[]; unhandled_ids: string[] };
  median_minutes: number | null;
  stops: AdoptionStop[];
  by_shift: AdoptionGroup[];
  by_day: AdoptionGroup[];
  by_channel: AdoptionChannel[];
  by_role: AdoptionRole[];
  kinds: AdoptionKind[];
  people: AdoptionPerson[] | null;
  nudges: AdoptionNudge[];
  has_shift_calendar: boolean;
  has_chat_channel: boolean;
  source: string;
}
