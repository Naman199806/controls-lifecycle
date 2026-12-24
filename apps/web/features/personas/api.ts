/**
 * Persona and line ownership services (brief 104): GET/PUT/DELETE /me/profile, /personas/members, /lines/{id}/people.
 * Offline (no API configured) they run on a small in-browser mock: the signed-in demo user's own choice is kept in
 * localStorage (guarded), everyone else lives in memory. The demo user is seeded as a line engineer with no home
 * line so the investor demo still opens on the dashboard; switch persona in the sidebar to see the others.
 * Shapes are local until main.py registers the router and contracts/openapi.json is regenerated (PR notes).
 */
import { api, API_CONFIGURED } from "@/lib/api";
import { JOB_PERSONA, type Job } from "./jobs";
import { defaultPersona, resolveHomeLine, type LineRole, type Persona, type Profile } from "./logic";

const enc = encodeURIComponent;
export const MOCK_ME = "00000000-0000-7000-8000-00000000me01";          // = features/tenants MOCK_USER_ID
export const PERSONA_STORAGE_KEY = "cl.persona.v1";

export interface LineAssignment { line_id: string; user_id: string; role: LineRole; created_at: string; confirmed?: boolean }

// ---- offline mock ----------------------------------------------------------------------------

/** `lines`: the lines the demo user picked themselves (Settings › My lines), kept across reloads. */
/** `auto`: the persona is the demo's starting one, not picked by the person (brief 183: the first-visit role card shows). */
interface Stored { persona?: Persona; home_line_id?: string | null; lines?: string[]; auto?: boolean; job?: Job | null }
interface MockDb {
  roles: Record<string, string>;
  profiles: Record<string, Stored>;
  people: LineAssignment[];
}

const AT = "2026-12-01T08:00:00Z";
let db: MockDb | null = null;

function seed(): MockDb {
  return {
    roles: {
      [MOCK_ME]: "owner",
      "0193b000-0000-7000-8000-0000000000a2": "admin",
      "0193b000-0000-7000-8000-0000000000a3": "member",
    },
    profiles: {
      [MOCK_ME]: { persona: "engineer", home_line_id: null, auto: true },
      "0193b000-0000-7000-8000-0000000000a3": { persona: "maintenance" },
    },
    people: [
      { line_id: "line-a1", user_id: "0193b000-0000-7000-8000-0000000000a2", role: "owner", created_at: AT },
      { line_id: "line-a1", user_id: "0193b000-0000-7000-8000-0000000000a3", role: "member", created_at: AT },
      { line_id: "line-a3", user_id: "0193b000-0000-7000-8000-0000000000a3", role: "member", created_at: AT },
    ],
  };
}

function readMine(): Stored | null {
  try {
    const raw = typeof window !== "undefined" ? window.localStorage.getItem(PERSONA_STORAGE_KEY) : null;
    if (!raw || raw.length > 2000) return null;
    const v = JSON.parse(raw) as Stored;
    return v && typeof v === "object" ? v : null;
  } catch { return null; }
}

function writeMine(v: Stored | null): void {
  try {
    if (v) window.localStorage.setItem(PERSONA_STORAGE_KEY, JSON.stringify(v));
    else window.localStorage.removeItem(PERSONA_STORAGE_KEY);
  } catch { /* storage blocked: the choice lasts until reload */ }
}

function mock(): MockDb {
  if (!db) {
    db = seed();
    const mine = readMine();
    if (mine) {
      const { lines, ...rest } = mine;
      db.profiles[MOCK_ME] = { ...db.profiles[MOCK_ME], ...rest, ...(rest.persona ? { auto: rest.auto ?? false } : {}) };   // a stored persona was picked by the person
      for (const id of Array.isArray(lines) ? lines.slice(0, 200) : []) {
        if (typeof id === "string") db.people.push({ line_id: id, user_id: MOCK_ME, role: "owner", created_at: AT, confirmed: false });
      }
    }
  }
  return db;
}

/** Test hook: forget the in-memory mock (the next call re-seeds and re-reads localStorage). */
export function resetPersonaMock(): void { db = null; }

function mockProfile(d: MockDb, userId: string, roleHint?: string | null): Profile {
  const role = d.roles[userId] ?? roleHint ?? "member";
  const stored = d.profiles[userId];
  const lines = d.people.filter((p) => p.user_id === userId).map((p) => ({ line_id: p.line_id, role: p.role, confirmed: p.confirmed !== false }));
  const chosen = stored?.home_line_id ?? null;
  return {
    user_id: userId, tenant_role: role,
    persona: stored?.persona ?? defaultPersona(role),
    persona_source: stored?.persona && !stored.auto ? "chosen" : "default",
    chosen_home_line_id: chosen, home_line_id: resolveHomeLine(chosen, lines), lines, updated_at: null, job: stored?.job ?? null,
  };
}

function mockSet(userId: string, patch: Stored): Profile {
  const d = mock();
  const job = d.profiles[userId]?.job;
  // Same rule as the API: an admin giving someone another workspace ends the job; your own view switch does not.
  if (job && userId !== MOCK_ME && patch.persona && JOB_PERSONA[job] !== patch.persona) patch = { ...patch, job: null };
  d.profiles[userId] = { ...d.profiles[userId], ...patch, ...(patch.persona ? { auto: false } : {}) };
  if (userId === MOCK_ME) writeMine({ ...d.profiles[userId], lines: myPicked(d) });
  return mockProfile(d, userId);
}

const myPicked = (d: MockDb) => d.people.filter((p) => p.user_id === MOCK_ME).map((p) => p.line_id);

const pause = () => new Promise((r) => setTimeout(r, 60));

// ---- services --------------------------------------------------------------------------------

export async function getMyProfile(): Promise<Profile> {
  if (!API_CONFIGURED) { await pause(); return mockProfile(mock(), MOCK_ME); }
  return api.get<Profile>("/me/profile");
}

export async function setMyProfile(patch: { persona?: Persona; home_line_id?: string | null }): Promise<Profile> {
  if (!API_CONFIGURED) return mockSet(MOCK_ME, patch);
  return api.put<Profile>("/me/profile", { body: patch });
}

/** Offline only: what the API does when a job is given (accepting an invite, or an admin changing it). */
export function setMockJob(userId: string, job: Job, lineId: string | null): void {
  mockSet(userId, { job, persona: JOB_PERSONA[job], ...(lineId ? { home_line_id: lineId } : {}) });
}

export async function resetMyProfile(): Promise<Profile> {
  if (!API_CONFIGURED) { delete mock().profiles[MOCK_ME]; writeMine(null); return mockProfile(mock(), MOCK_ME); }
  return api.delete<Profile>("/me/profile");
}

/** Pick the lines I own: they become exactly `lineIds`; new ones wait for an owner/admin to confirm. */
export async function setMyLines(lineIds: string[]): Promise<Profile> {
  const ids = [...new Set(lineIds)].slice(0, 200);
  if (!API_CONFIGURED) {
    const d = mock();
    d.people = d.people.filter((p) => p.user_id !== MOCK_ME || ids.includes(p.line_id));
    for (const id of ids) {
      if (!d.people.some((p) => p.user_id === MOCK_ME && p.line_id === id)) {
        d.people.push({ line_id: id, user_id: MOCK_ME, role: "owner", created_at: new Date().toISOString(), confirmed: false });
      }
    }
    writeMine({ ...d.profiles[MOCK_ME], lines: myPicked(d) });
    return mockProfile(d, MOCK_ME);
  }
  return api.put<Profile>("/me/lines", { body: { line_ids: ids } });
}

export async function listMemberProfiles(): Promise<Profile[]> {
  if (!API_CONFIGURED) { const d = mock(); return Object.keys(d.roles).map((u) => mockProfile(d, u)); }
  return (await api.get<{ items: Profile[] }>("/personas/members")).items;
}

export async function setMemberProfile(userId: string, patch: { persona?: Persona; home_line_id?: string | null }): Promise<Profile> {
  if (!API_CONFIGURED) return mockSet(userId, patch);
  return api.put<Profile>(`/personas/members/${enc(userId)}`, { body: patch });
}

export async function listLinePeople(lineId: string): Promise<LineAssignment[]> {
  if (!API_CONFIGURED) return mock().people.filter((p) => p.line_id === lineId);
  return (await api.get<{ items: LineAssignment[] }>(`/lines/${enc(lineId)}/people`)).items;
}

export async function assignLine(lineId: string, userId: string, role: LineRole): Promise<LineAssignment> {
  if (!API_CONFIGURED) {
    const d = mock();
    const old = d.people.find((p) => p.line_id === lineId && p.user_id === userId);
    if (old) { old.role = role; old.confirmed = true; return old; }
    const a = { line_id: lineId, user_id: userId, role, created_at: new Date().toISOString(), confirmed: true };
    d.people.push(a);
    return a;
  }
  return api.put<LineAssignment>(`/lines/${enc(lineId)}/people/${enc(userId)}`, { body: { role } });
}

export async function unassignLine(lineId: string, userId: string): Promise<void> {
  if (!API_CONFIGURED) { const d = mock(); d.people = d.people.filter((p) => !(p.line_id === lineId && p.user_id === userId)); return; }
  await api.delete(`/lines/${enc(lineId)}/people/${enc(userId)}`);
}

// ---- fallback when the API cannot answer (router not deployed yet, API-key mode) ------------------

/** A profile from the tenant role plus this browser's own choice. Used only when /me/profile fails. */
export function fallbackProfile(userId: string | null, tenantRole: string | null): Profile {
  const mine = readMine();
  return {
    user_id: userId ?? "", tenant_role: tenantRole ?? "member",
    persona: mine?.persona ?? defaultPersona(tenantRole), persona_source: mine?.persona ? "chosen" : "default",
    chosen_home_line_id: mine?.home_line_id ?? null, job: mine?.job ?? null,
    home_line_id: mine?.home_line_id ?? (Array.isArray(mine?.lines) ? mine.lines[0] ?? null : null),
    lines: (Array.isArray(mine?.lines) ? mine.lines : []).map((id) => ({ line_id: id, role: "owner" as const, confirmed: false })),
    updated_at: null,
  };
}

export function setFallback(userId: string | null, tenantRole: string | null, patch: Stored | null): Profile {
  writeMine(patch ? { ...readMine(), ...patch } : null);
  return fallbackProfile(userId, tenantRole);
}
