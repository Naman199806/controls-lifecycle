/** The org chart as GET /org serves it (brief 223). Visibility is the server's: the web shows what it is given. */
export type Level = "director" | "manager" | "lead" | "individual";
export type LinkRef = { kind: string; target_id: string; label: string };
export type Department = { id: string; key: string; name: string; scope: "company" | "plant"; plant_id: string | null; hidden: boolean };
export type PositionView = {
  id: string; user_id: string | null; name: string | null; email: string | null; joined: boolean | null;
  title: string; department_id: string | null; plant_id: string | null; level: Level;
  reports_to_position_id: string | null; manager_name: string | null; dotted_lines: LinkRef[]; owns: LinkRef[];
};
export type Named = { id: string; name: string };
export type Targets = {
  plants: Named[]; lines: (Named & { plant_id: string })[]; machines: (Named & { line_id: string })[];
  projects: Named[]; teams: (Named & { plant_id: string })[]; members: { id: string; name: string | null }[];
};
export type DottedWork = { scope: "slice"; user_id: string; name: string | null; title: string; dotted_lines: LinkRef[] };
export type OrgView = {
  me: { user_id: string; position_id: string | null; can_edit: boolean; sees_all: boolean };
  departments: Department[]; positions: PositionView[]; dotted_work: DottedWork[]; targets: Targets;
};
export type Health = {
  people_without_department: { user_id: string; name: string; title: string | null }[];
  lines_without_owner: Named[];
  machines_without_owner: (Named & { line_id: string })[];
  wide_spans: { user_id: string; name: string; direct_reports: number }[];
  vacant_positions: { position_id: string; title: string }[];
  max_direct_reports: number;
};
export type ImportRow = {
  line: number; email: string; title: string; department: string | null; plant: string | null; manager_email: string | null;
  level: string | null; name: string | null; dotted: { kind: string; label: string }[]; action: "create" | "update";
  errors: string[]; warnings: string[];
};
export type ImportPreview = { ok: boolean; error_count: number; file_errors: string[]; rows: ImportRow[] };
export type HistoryItem = { title: string; level: string; manager_name: string | null; started_at: string; ended_at: string | null };
export type PositionInput = {
  title?: string; level?: Level; department?: string | null; plant_id?: string | null;
  email?: string; name?: string; user_id?: string; vacate?: boolean;
};
