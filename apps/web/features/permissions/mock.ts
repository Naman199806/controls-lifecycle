/** Labelled sample for the offline demo. Mirrors the server's fixed defaults (store.permissions.ACTIONS); the API is the truth. */
import type { LinkItem, MatrixRow, PermissionsView } from "./types";

const ROLES = [
  { id: "manager", label: "Manager" }, { id: "maintenance", label: "Technician" }, { id: "line_owner", label: "Supervisor or engineer" },
  { id: "quality", label: "Quality" }, { id: "controls", label: "Controls" }, { id: "operator", label: "Operator" },
];
const DOMAINS = [
  { id: "tickets", label: "Tickets" }, { id: "projects", label: "Projects" }, { id: "line_book", label: "Line book" },
  { id: "routing", label: "Teams and routing" }, { id: "connections", label: "Connections" }, { id: "plant_settings", label: "Plant settings" },
];
const STAFF = ["manager", "maintenance", "line_owner", "quality", "controls"];
const ALL = [...STAFF, "operator"];

// [action, label, default roles, safety-floor roles]
const SPEC: [string, string, string[], string[]][] = [
  ["tickets.create", "Create a ticket", ALL, []],
  ["tickets.comment", "Comment on a ticket", ALL, []],
  ["tickets.create_label", "Create a new ticket label", ["manager", "maintenance", "line_owner", "controls"], []],
  ["tickets.assign", "Assign or reassign a ticket", ["manager", "maintenance", "line_owner", "controls", "operator"], []],
  ["tickets.close", "Close a ticket", ["manager", "maintenance", "line_owner", "controls", "operator"], []],
  ["tickets.see_restricted", "See restricted tickets", ["manager", "quality"], []],
  ["projects.edit", "Edit projects", ["manager", "line_owner", "controls"], []],
  ["projects.post_status", "Post a project status", ALL, []],
  ["line_book.edit_general", "Edit general line-book sections", ALL, []],
  ["line_book.propose_change", "Propose a change to a controlled section", ALL, []],
  ["line_book.approve.settings", "Approve: Machine settings and setpoints", ["controls", "line_owner", "manager"], ["controls"]],
  ["line_book.approve.recipe", "Approve: Recipes and changeover", ["line_owner", "quality", "manager"], ["quality"]],
  ["line_book.approve.safety", "Approve: Safety rules and LOTO points", ["quality", "manager", "controls"], ["quality"]],
  ["line_book.approve.quality_spec", "Approve: Quality specs and inspection limits", ["quality", "manager"], ["quality"]],
  ["line_book.approve.sop_steps", "Approve: SOP steps", ["maintenance", "line_owner", "quality", "manager"], ["quality"]],
  ["line_book.approve.plc_version", "Approve: PLC and program versions", ["controls", "manager"], ["controls"]],
  ["line_book.approve.substitution_bom", "Approve: Spare substitutions and BOM", ["maintenance", "controls", "manager"], ["maintenance"]],
  ["routing.edit", "Edit teams, routing rules and owners", ["manager"], []],
  ["connections.edit", "Edit live connections", ["manager", "controls"], []],
  ["plant_settings.edit", "Edit plant settings", ["manager"], []],
  ["plant_settings.lines", "Set up lines, stations and machines", ["manager", "maintenance", "line_owner", "controls"], []],
  ["plant_settings.publish_layout", "Publish a line's layout", ["manager", "maintenance", "line_owner", "controls"], []],
  ["plant_settings.maintenance", "Edit maintenance plans and machine records", ["manager", "maintenance", "line_owner", "controls"], []],
  ["plant_settings.limits", "Set quality limits and baselines", ["manager", "line_owner", "quality", "controls"], []],
  ["plant_settings.spares", "Manage spares, stock and buying", ["manager", "maintenance", "line_owner", "controls"], []],
  ["plant_settings.import", "Import plant data files", STAFF, []],
];

const matrix: MatrixRow[] = SPEC.map(([action, label, roles, floor]) => ({
  action, label, domain: action.split(".")[0],
  roles: Object.fromEntries(ROLES.map((r) => [r.id, { allowed: roles.includes(r.id), default: roles.includes(r.id), tightened: false, locked: floor.includes(r.id) }])),
  team_overrides: [],
}));

export const MOCK_PERMISSIONS: PermissionsView = {
  roles: ROLES, domains: DOMAINS, matrix, admin_only: ["permissions.edit", "links.manage", "audit.read"],
  teams: [{ id: "t-maint", name: "Maintenance" }, { id: "t-ctrl", name: "Controls" }, { id: "t-qual", name: "Quality" }],
  me: { role: "manager", tenant_admin: true, allowed: SPEC.map((s) => s[0]) },
  rules: [
    "Defaults are fixed. An admin can take a permission away from a role (or from one team's members); nobody can add one.",
    "Safety floor: the roles a controlled line-book change always needs cannot be removed.",
    "Owners and admins can always do everything, so tightening never locks the plant out.",
  ],
};

const iso = (d: Date) => d.toISOString();
const ago = (days: number) => iso(new Date(Date.now() - days * 86_400_000));
const ahead = (days: number) => iso(new Date(Date.now() + days * 86_400_000));

export const MOCK_LINKS: LinkItem[] = [
  { id: "l-board", plant_id: "p1", plant_name: "Plant 1", kind: "board", ticket_id: null, ticket_number: null, ticket_title: null, label: "Shift board",
    created_by: "u-erin", created_by_name: "Erin Boss", created_at: ago(9), expires_at: ahead(21), revoked_at: null, last_opened_at: ago(0), open_count: 212, status: "active" },
  { id: "l-guest", plant_id: "p1", plant_name: "Plant 1", kind: "guest", ticket_id: "t-42", ticket_number: 42, ticket_title: "Servo fault on filler", label: "OEM service tech",
    created_by: "u-ravi", created_by_name: "Ravi Menon", created_at: ago(2), expires_at: ahead(5), revoked_at: null, last_opened_at: ago(1), open_count: 3, status: "active" },
  { id: "l-guest2", plant_id: "p1", plant_name: "Plant 1", kind: "guest", ticket_id: "t-37", ticket_number: 37, ticket_title: "Conveyor jam, line 2", label: "Integrator",
    created_by: "u-lena", created_by_name: "Lena Fischer", created_at: ago(6), expires_at: ahead(1), revoked_at: null, last_opened_at: null, open_count: 0, status: "active" },
];
