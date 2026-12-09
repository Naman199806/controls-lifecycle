/** Embed and chat shapes (brief 117), mirroring services/api/src/api/routes/embed.py and chat.py. Hand-written until
 *  the routers are registered in api.main and contracts/openapi.json is regenerated (see the PR's integration notes). */

export interface EmbedRung {
  citation: string;
  program: string;
  routine: string;
  number: number;
  comment: string | null;
  text: string;
}

export interface EmbedFault {
  id: string;
  title: string;
  severity: number;
  fault_code: string | null;
  started_at: string;
  meaning: string | null;
  remedy: string | null;
  manual: string | null;
  page: number | null;
  quote: string | null;
  rung: EmbedRung | null;
}

export interface EmbedFix {
  source: "incident" | "work_order";
  id: string;
  title: string;
  fix: string;
  fault_code: string | null;
  done_at: string | null;
}

export interface EmbedSpare {
  catalog_number: string;
  raw_catalog_number: string;
  installed: number;
  on_shelf: number;
  locations: string[];
}

export interface EmbedSop {
  id: string;
  title: string;
  kind: string;
  fault_code: string | null;
}

export interface EmbedMachine {
  machine: { id: string; name: string; line_id: string; line_name: string; plant_name: string };
  scope: "machine" | "line";
  view_only: boolean;
  open_faults: EmbedFault[];
  fixes: EmbedFix[];
  spares: EmbedSpare[];
  sops: EmbedSop[];
  app_path: string;
  fetched_at: string;
}

export interface EmbedBoardMachine {
  id: string;
  name: string;
  open_faults: number;
  top_title: string | null;
  top_code: string | null;
  top_severity: number | null;
  top_started_at: string | null;
}

export interface EmbedLine {
  line_id: string;
  line_name: string;
  plant_name: string;
  view_only: boolean;
  machines: EmbedBoardMachine[];
  fetched_at: string;
}

export interface EmbedToken {
  id: string;
  scope: "machine" | "line";
  machine_id: string | null;
  line_id: string | null;
  prefix: string;
  label: string | null;
  allowed_origins: string[];
  expires_at: string | null;
  revoked: boolean;
  revoked_at: string | null;
  last_used_at: string | null;
  created_at: string;
  embed_path: string;
}

export interface EmbedTokenCreated extends EmbedToken {
  token: string;
  embed_url: string;
}

export interface ChatChannel {
  channel_id: string;
  line_id: string;
  name: string | null;
}

export interface ChatInstall {
  id: string;
  platform: "teams" | "slack";
  workspace_id: string;
  workspace_name: string | null;
  status: "active" | "disabled";
  secret_ref: string | null;
  channels: ChatChannel[];
  created_at: string | null;
}

export interface ChatLogEntry {
  id: string;
  channel_id: string;
  line_id: string | null;
  machine_id: string | null;
  fault_code: string | null;
  question: string;
  asked_by: string | null;
  status: string;
  answer_id: string | null;
  answer: { headline?: string; status?: string; text?: string; citations?: { n: number; label: string }[] };
  created_at: string | null;
  answered_at: string | null;
}
