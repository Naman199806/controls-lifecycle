export type MatrixCell = { allowed: boolean; default: boolean; tightened: boolean; locked: boolean };
export type MatrixRow = {
  action: string; domain: string; label: string; roles: Record<string, MatrixCell>;
  team_overrides?: { role: string; team_id: string }[];
};
export type RoleInfo = { id: string; label: string };
export type DomainInfo = { id: string; label: string };
export type PermissionsView = {
  roles: RoleInfo[]; domains: DomainInfo[]; matrix: MatrixRow[]; admin_only: string[];
  teams: { id: string; name: string }[];
  me: { role: string | null; tenant_admin: boolean; allowed: string[] };
  rules: string[];
};
export type Security = { plant_id: string; session_timeout_minutes: number; min: number; max: number };
export type LinkItem = {
  id: string; plant_id: string; plant_name: string; kind: "board" | "guest"; ticket_id: string | null;
  ticket_number: number | null; ticket_title: string | null; label: string; created_by: string | null;
  created_by_name: string | null; created_at: string; expires_at: string | null; revoked_at: string | null;
  last_opened_at: string | null; open_count: number; status: "active" | "expired" | "revoked";
};
export type LinksView = { items: LinkItem[]; defaults: { board_days: number; guest_days: number } };
