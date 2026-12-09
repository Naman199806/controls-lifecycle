/** Floor app shapes (brief 110), mirroring services/api/src/api/routes/floor.py. Hand-written until the router is
 *  registered in api.main and contracts/openapi.json is regenerated (see the PR's integration notes). */

export interface FloorTag {
  id: string;
  machine_id: string;
  machine_name: string;
  token: string;
  printed_at: string | null;
  revoked: boolean;
  revoked_at: string | null;
  created_at: string;
}

export interface Resolved {
  tag_id: string;
  machine_id: string;
  machine_name: string;
  line_id: string;
  line_name: string;
  plant_id: string;
  plant_name: string;
}

export interface FloorFault {
  id: string;
  title: string;
  status: string;
  severity: number;
  fault_code: string | null;
  started_at: string;
}

export interface FloorFix {
  source: "incident" | "work_order";
  id: string;
  title: string;
  fix: string;
  fault_code: string | null;
  done_at: string | null;
}

export interface FloorSpare {
  catalog_number: string;
  series: string | null;
  raw_catalog_number: string;
  installed: number;
  on_shelf: number;
  locations: { storeroom: string; bin: string | null }[];
}

export interface FloorSop {
  id: string;
  title: string;
  kind: string;
  fault_code: string | null;
  version: number;
}

export interface PartUsed {
  catalog_number: string;
  quantity: number;
}

export interface FloorLogIn {
  client_id: string;
  machine_id: string;
  logged_at: string;
  note?: string | null;
  voice_text?: string | null;
  photo_ref?: string | null;
  photo_caption?: string | null;
  parts_used: PartUsed[];
  minutes?: number | null;
  started_at?: string | null;
  tag_id?: string | null;
}

export interface FloorLogOut {
  id: string;
  client_id: string;
  machine_id: string;
  conflict_of: string | null;
  tag_id: string | null;
  note: string | null;
  voice_text: string | null;
  photo_url: string | null;
  photo_caption: string | null;
  parts_used: { catalog_number: string; series: string | null; raw: string; quantity: number }[];
  minutes: number | null;
  started_at: string | null;
  logged_at: string;
  stock_status: "none" | "proposed" | "accepted" | "rejected";
  stock_note: string | null;
  stock_decided_at: string | null;
  logged_by: string | null;
  created_at: string;
}

/** Line main for a machine (brief 128): kept with the saved card, so it opens without signal. A draft is the
 *  signed-in person's own and is labelled; a card saved before brief 128 has no `line_main`. */
export interface FloorLineMain {
  label: "line main" | "draft";
  title: string;
  kind: string;
  revision: string | null;
  text: string | null;
  library_item_id: string | null;
  workspace_item_id: string | null;
}

export interface FloorCard {
  machine: { id: string; name: string; line_id: string; line_name: string; plant_id: string; plant_name: string };
  open_faults: FloorFault[];
  fixes: FloorFix[];
  spares: FloorSpare[];
  sops: FloorSop[];
  recent_logs: FloorLogOut[];
  line_main?: FloorLineMain[];
  fetched_at: string;
}

export interface SyncResponse {
  accepted: FloorLogOut[];
  duplicates: string[];
  conflicts: FloorLogOut[];
}

export interface PhotoOut {
  photo_ref: string;
  media_type: string;
}
