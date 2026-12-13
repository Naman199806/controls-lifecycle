/** Offline stand-in for the line members API (no API configured). Sample data only; the real rule lives in the
 *  database (line_can_read). It mirrors it so the screens and tests can show a contractor losing access. */
import type { LineMainSource, LineMember, LineMemberIn, LineMembers, LineMemberRole, MyLineAccess, Person } from "./types";

export const PEOPLE: Person[] = [
  { user_id: "u-olga", name: "Olga Novak", role: "owner" },
  { user_id: "u-erin", name: "Erin Walsh", role: "member" },
  { user_id: "u-tom-x", name: "Tom Reyes", role: "member" },
  { user_id: "u-cory", name: "Cory Blake", role: "viewer" },
  { user_id: "u-dana", name: "Dana Fox", role: "member" },
];
const ADMINS = new Set(["u-olga"]);

const iso = (d: Date) => d.toISOString().slice(0, 10);
export const mockToday = () => iso(new Date());
export const addDays = (day: string, n: number) => iso(new Date(Date.parse(`${day}T00:00:00Z`) + n * 86_400_000));

interface Db { members: LineMember[]; everyone: boolean }
let db: Db | null = null;
let seq = 0;

function seed(): Db {
  const t = mockToday();
  const mk = (user_id: string, role: LineMemberRole, until: string | null): LineMember => {
    const p = PEOPLE.find((x) => x.user_id === user_id)!;
    return { id: `lm-${seq++}`, line_id: "line-3", user_id, role, display_name: p.name, until, active: true, expired: false, created_at: `${t}T08:00:00Z` };
  };
  return { everyone: true, members: [mk("u-olga", "owner", null), mk("u-erin", "engineer", null), mk("u-cory", "contractor", addDays(t, 12))] };
}
const get = (): Db => (db ??= seed());
export function resetMock(): void { db = seed(); }

const withState = (m: LineMember, today: string): LineMember => {
  const expired = m.until !== null && m.until < today;
  return { ...m, expired, active: !expired };
};

export function mockMembers(lineId: string, today = mockToday()): LineMembers {
  const members = get().members.filter((m) => m.line_id === lineId || lineId).map((m) => withState(m, today));
  const soon = members.filter((m) => m.until !== null && !m.expired && m.until <= addDays(today, 14));
  return { line_id: lineId, members, expiring_soon: soon, everyone_reads_every_line: get().everyone, can_manage: true,
    roles: ["owner", "engineer", "maintenance", "operator", "viewer", "contractor"] };
}

export function mockAdd(lineId: string, f: LineMemberIn): LineMember {
  if (get().members.some((m) => m.user_id === f.user_id)) throw new Error("That person is already on this line.");
  const m: LineMember = { id: `lm-${seq++}`, line_id: lineId, user_id: f.user_id, role: f.role, display_name: f.display_name,
    until: f.until, active: true, expired: false, created_at: new Date().toISOString() };
  get().members.push(m);
  return m;
}

export function mockUpdate(id: string, patch: { role?: LineMemberRole; until?: string | null }): LineMember {
  const m = get().members.find((x) => x.id === id);
  if (!m) throw new Error("We could not find that. Refresh the page and try again.");
  if (patch.role) m.role = patch.role;
  if (patch.until !== undefined) m.until = patch.until;
  return withState(m, mockToday());
}

export function mockRemove(id: string): void { db = { ...get(), members: get().members.filter((m) => m.id !== id) }; }
export function mockSetAccess(everyone: boolean): boolean { get().everyone = everyone; return everyone; }
export const mockAccess = (): boolean => get().everyone;

/** The database rule: admins always; a row decides for its own person (an ended row denies); else the setting. */
export function mockMyAccess(lineId: string, userId: string, today = mockToday()): MyLineAccess {
  const row = get().members.find((m) => m.user_id === userId && (m.line_id === lineId || true));
  const mine = row ? withState(row, today) : null;
  const can = ADMINS.has(userId) ? true : mine ? mine.active : get().everyone;
  return { can_read: can, role: mine?.role ?? null, until: mine?.until ?? null, expired: !!mine?.expired };
}

export const MOCK_LINE_MAIN: LineMainSource[] = [
  { label: "line main", title: "E21 capper jam: clear the starwheel", kind: "troubleshooting", revision: "B",
    text: "1. Stop the capper at the end of the cycle.\n2. Clear the cap from the starwheel pocket.\n3. Reset E21 on the HMI and run 10 caps.",
    library_item_id: "lm-1", workspace_item_id: null },
  { label: "line main", title: "Capper torque settings", kind: "settings", revision: "A",
    text: "Cap torque is set on the HMI recipe page.", library_item_id: "lm-2", workspace_item_id: null },
];
