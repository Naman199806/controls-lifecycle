/** Who can do what (brief 206): pure helpers for the permission matrix, links and timeout screens. Unit-tested. */
import type { LinkItem, MatrixCell, MatrixRow, DomainInfo, RoleInfo } from "./types";

export function roleLabel(roles: RoleInfo[], id: string): string {
  return roles.find((r) => r.id === id)?.label ?? id;
}

export function groupByDomain(matrix: MatrixRow[], domains: DomainInfo[]): { id: string; label: string; rows: MatrixRow[] }[] {
  return domains.map((d) => ({ ...d, rows: matrix.filter((r) => r.domain === d.id) })).filter((g) => g.rows.length > 0);
}

export function cellText(c: MatrixCell): string {
  if (c.tightened) return "Removed by an admin";
  if (!c.allowed) return "Not allowed";
  return c.locked ? "Allowed (safety rule)" : "Allowed";
}

/** Tighten-only: flip a cell the defaults gave, never add one, never touch a safety rule. Returns the same array when nothing changes. */
export function toggleCell(matrix: MatrixRow[], action: string, role: string): MatrixRow[] {
  const row = matrix.find((r) => r.action === action);
  const cell = row?.roles[role];
  if (!row || !cell || !cell.default || cell.locked) return matrix;
  return matrix.map((r) => r.action !== action ? r : {
    ...r, roles: { ...r.roles, [role]: { ...cell, allowed: !cell.allowed, tightened: cell.allowed } },
  });
}

/** What the server stores: one deny per default the admin took away (plant-wide ones; team ones are kept as they are). */
export function overridesFromMatrix(matrix: MatrixRow[]): { action: string; role: string }[] {
  const out: { action: string; role: string }[] = [];
  for (const r of matrix) for (const [role, c] of Object.entries(r.roles)) if (c.tightened) out.push({ action: r.action, role });
  return out.sort((a, b) => a.action.localeCompare(b.action) || a.role.localeCompare(b.role));
}

export function timeoutLabel(minutes: number): string {
  if (minutes % 60 === 0) { const h = minutes / 60; return h === 1 ? "1 hour" : `${h} hours`; }
  return `${minutes} minutes`;
}

export const TIMEOUT_CHOICES = [15, 30, 60, 120, 240, 480, 720, 1440];

const DAY = 86_400_000;

export function linkExpiry(l: Pick<LinkItem, "expires_at" | "status">, now = new Date()): string {
  if (l.status === "revoked") return "revoked";
  if (l.status === "expired") return "expired";
  if (!l.expires_at) return "never";
  const ms = new Date(l.expires_at).getTime() - now.getTime();
  if (ms <= 0) return "expired";
  const sameDay = new Date(l.expires_at).toISOString().slice(0, 10) === now.toISOString().slice(0, 10);
  if (sameDay) return "today";
  const days = Math.ceil(ms / DAY);
  return days <= 1 ? "tomorrow" : `in ${days} days`;
}

export function linkLastOpened(l: Pick<LinkItem, "last_opened_at" | "open_count">, now = new Date()): string {
  if (!l.last_opened_at) return "never opened";
  const ms = now.getTime() - new Date(l.last_opened_at).getTime();
  const hours = Math.floor(ms / 3_600_000);
  const ago = hours < 1 ? "just now" : hours < 24 ? `${hours} ${hours === 1 ? "hour" : "hours"} ago` : `${Math.floor(hours / 24)} ${Math.floor(hours / 24) === 1 ? "day" : "days"} ago`;
  return `${ago} · ${l.open_count} ${l.open_count === 1 ? "open" : "opens"}`;
}

export function linkTarget(l: Pick<LinkItem, "kind" | "plant_name" | "ticket_number" | "ticket_title" | "label">): string {
  return l.kind === "guest" && l.ticket_number != null ? `Ticket ${l.ticket_number}: ${l.ticket_title ?? ""}`.trim() : `${l.label} · ${l.plant_name}`;
}
