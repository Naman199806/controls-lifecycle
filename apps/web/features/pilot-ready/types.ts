/** Pilot ready (brief 243). Mirrors services/api/src/api/routes/pilot_ready.py field for field; replace with
 *  `components["schemas"]` when the generated client is wired for this router. */
export type LineStatus = "ready" | "in_progress" | "no_data";
export type TemplateGroup = "cmms" | "mes";

export interface ImportTemplate {
  key: string; name: string; group: TemplateGroup; target: "stops" | "work_orders"; source_name: string; file_type: string;
  sample: string; headers: string[]; mapping: Record<string, string>; how_to_export: string;
}

export interface ReadyItem {
  key: string; title: string; passed: boolean; number: string; rule: string; fix: string | null;
  /** Where the fix is done: a key the page maps to a link. */
  fix_to: string;
}

export interface PilotReady {
  line_id: string; line: string; items: ReadyItem[]; passed: number; total: number; ready: boolean; status: LineStatus;
  first_data: string | null; days_since_first_data: number | null; rule_version: string; source: string;
}

export interface DashboardLine {
  line_id: string; line: string; plant: string; status: LineStatus; passed: number; total: number; failing: string[];
  first_data: string | null; days_since_first_data: number | null; first_win: string | null; first_win_at: string | null;
}
export interface Dashboard { lines: DashboardLine[]; ready: number; next_cursor: string | null }

export interface ProofRead { address: string; role: string; machine: string | null }
export interface ProofConnection {
  connection_id: string; plant: string; line: string; kind: string; endpoint: string; status: string; direction: "read";
  signals_read: number; reads: ProofRead[]; reads_truncated: boolean;
}
export interface Proof { statement: string; connections: ProofConnection[]; generated_at: string }
