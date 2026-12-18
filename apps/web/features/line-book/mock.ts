"use client";
/**
 * The line book in the browser demo (brief 202). The API tables and routes exist (db/migrations/0202, services/api routes/
 * line_book.py); offline (no API configured) the same rules run here on synthetic data kept in this browser (localStorage),
 * returning the same shapes as the API. Teams and who is on them come from brief 200's config. Nothing here is customer data and
 * nothing is written to a PLC, MES or CMMS: an approved setpoint is a record and an instruction to people.
 */
import { mockPause } from "@/lib/api/mock-latency";
import { loadRoutingConfig } from "@/features/teams/config-store";
import { BOSS, ME, PEOPLE } from "@/features/tickets/seed";
import { getLine, getMachine, getPlant, listLines, listMachines } from "@/features/plants/api";
import {
  BookError, TYPE_BY_KEY, SECTION_TYPES, RULES_SOURCE, canDecide, checkMatrixEdit, contentText, diffContent, emptyContent, evaluate,
  newId, publishState, reminderLevel, requiredTeams, resolveType, sameContent, snippet, typeLabel, validateContent,
  type DecisionRec, type TeamRef, type TypeOverride,
} from "./logic";
import type {
  Ack, ChangeDetail, ChangeIn, ChangeStatus, ChangeSummary, Content, ContentKind, Diff, Fact, KeyFacts, Overview, Page, PageKind,
  PageSummary, PathItem, Reminder, SearchHit, Section, Settings, Unacknowledged, Version,
} from "./types";

export interface Actor { id: string; name: string }
const KEY = "racklore.book.v1";
const ACTOR_KEY = "racklore.book.actor.v1";
const listeners = new Set<() => void>();
const nowIso = () => new Date().toISOString();
const todayStr = () => new Date().toISOString().slice(0, 10);

// ---- state ------------------------------------------------------------------------------------------------------

interface PageRec { id: string; plant_id: string; line_id: string | null; machine_id: string | null; kind: PageKind; title: string; owner_id: string | null; owner_name: string | null; restricted: boolean; viewers: string[]; archived: boolean; created_by_name: string; created_at: string; updated_at: string }
interface SectionRec { id: string; page_id: string; position: number; type: string; title: string; content_kind: ContentKind; content: Content; version: number; updated_by_name: string | null; updated_at: string }
interface VersionRec extends Version { section_id: string; content: Content }
interface ChangeRec {
  id: string; plant_id: string; ref: string; kind: "edit" | "make_general"; section_id: string | null; page_id: string | null; section_type: string; status: ChangeStatus;
  title: string; proposed_title: string | null; proposed_content: Content | null; base_version: number; reason: string; impact: ChangeSummary["impact"];
  effective_on: string | null; ticket_id: string | null; project_id: string | null; moc_ref: string | null; attachments: ChangeSummary["attachments"];
  required: TeamRef[]; round: number; requested_by: string; requested_by_name: string; created_at: string; submitted_at: string | null;
  decided_at: string | null; published_at: string | null; published_version: number | null; closed_reason: string | null; updated_at: string;
}
interface DecisionDb extends DecisionRec { change_id: string; round: number }
interface EventDb { id: string; change_id: string; kind: "comment" | "state"; body: string; by_id: string; by_name: string; created_at: string }
interface AckDb extends Ack { user_id: string; user_name: string }
interface Db {
  pages: PageRec[]; sections: SectionRec[]; versions: VersionRec[]; changes: ChangeRec[]; decisions: DecisionDb[]; events: EventDb[]; acks: AckDb[];
  overrides: Record<string, TypeOverride>; ref: number; seeded: boolean;
}

let memory: string | null = null;
function load(): Db {
  let text = memory;
  if (text === null) { try { text = window.localStorage.getItem(KEY); } catch { text = null; } }
  if (text) { try { return JSON.parse(text) as Db; } catch { /* unreadable: start clean */ } }
  return { pages: [], sections: [], versions: [], changes: [], decisions: [], events: [], acks: [], overrides: {}, ref: 0, seeded: false };
}
function save(db: Db): void {
  const text = JSON.stringify(db);
  try { window.localStorage.setItem(KEY, text); memory = null; } catch { memory = text; }
  listeners.forEach((f) => f());
}
export const subscribe = (cb: () => void) => { listeners.add(cb); window.addEventListener("storage", cb); return () => { listeners.delete(cb); window.removeEventListener("storage", cb); }; };
export function resetMockBook(): void { memory = null; try { window.localStorage.removeItem(KEY); window.localStorage.removeItem(ACTOR_KEY); } catch { /* nothing stored */ } listeners.forEach((f) => f()); }

/** Run a change on the stored state and save it. A thrown error saves nothing. */
async function tx<T>(fn: (db: Db) => T | Promise<T>): Promise<T> {
  const db = load();
  await ensureSeed(db);
  const out = await fn(db);
  save(db);
  return out;
}
async function read<T>(fn: (db: Db) => T | Promise<T>): Promise<T> {
  const db = load();
  const fresh = await ensureSeed(db);
  if (fresh) save(db);
  const out = await fn(db);
  return out;
}

// ---- who is acting, and the teams (brief 200) ------------------------------------------------------------------------

/** The demo person acting. Offline demo only: the real app signs you in. */
export function getActor(): Actor {
  try { const v = window.localStorage.getItem(ACTOR_KEY); if (v) { const a = PEOPLE.find((p) => p.id === v); if (a) return a; } } catch { /* default */ }
  return ME;
}
export function setActor(id: string): void { try { window.localStorage.setItem(ACTOR_KEY, id); } catch { /* ignore */ } listeners.forEach((f) => f()); }
export const DEMO_PEOPLE = PEOPLE;

interface MockTeam extends TeamRef { lead_id: string | null; member_ids: string[] }
const EHS: MockTeam = { id: "t-ehs", name: "EHS", lead_id: BOSS.id, member_ids: [BOSS.id] };
function teams(): MockTeam[] {
  const cfg = loadRoutingConfig();
  const list: MockTeam[] = cfg.teams.map((t) => ({ id: t.id, name: t.name, lead_id: t.lead_id, member_ids: [...new Set([...(t.member_ids ?? []), ...(t.lead_id ? [t.lead_id] : [])])] }));
  return list.some((t) => t.name.toLowerCase() === "ehs") ? list : [...list, EHS];
}
const myTeamIds = (actor: Actor): Set<string> => new Set(teams().filter((t) => t.member_ids.includes(actor.id)).map((t) => t.id));
const rules = (db: Db) => Object.fromEntries(SECTION_TYPES.map((t) => [t.key, resolveType(t.key, db.overrides, teams())]));

// ---- seed -------------------------------------------------------------------------------------------------------------

const SETPOINTS = {
  columns: [{ key: "name", label: "Setpoint", unit: "" }, { key: "value", label: "Value", unit: "ml" }, { key: "min", label: "Min", unit: "ml" }, { key: "max", label: "Max", unit: "ml" }],
  rows: [
    { id: "sp1", cells: { name: "Fill volume, 500 ml bottle", value: "502", min: "495", max: "510" } },
    { id: "sp2", cells: { name: "Cap torque", value: "12", min: "10", max: "14" } },
    { id: "sp3", cells: { name: "Conveyor speed", value: "1.2", min: "0.8", max: "1.5" } },
  ],
};

async function ensureSeed(db: Db): Promise<boolean> {
  if (db.seeded) return false;
  db.seeded = true;
  const by: Actor = BOSS;
  const p = await ensurePage(db, by, { line_id: "line-a1" });
  const secs = db.sections.filter((s) => s.page_id === p.id);
  const sec = (t: string) => secs.find((s) => s.type === t)!;
  writeVersion(db, sec("contacts"), "Contacts", { people: [
    { id: "c1", name: "Dev Patel", role: "Controls engineer", phone: "555-0142", email: "", shift: "night" },
    { id: "c2", name: "Maria Gomez", role: "Maintenance lead", phone: "555-0107", email: "", shift: "day" }] }, "Added the shift contacts", by);
  writeVersion(db, sec("shift_pattern"), "Shift pattern", { text: "Three shifts, Monday to Friday: day 06:00 to 14:00, evening 14:00 to 22:00, night 22:00 to 06:00.\nWeekend: one shift on demand." }, "Shift pattern written", by);
  writeVersion(db, sec("announcements"), "Announcements", { text: "Changeover to the 500 ml bottle moves to Tuesday. Bring spare grippers." }, "Announcement", by);
  writeVersion(db, sec("settings"), "Machine settings and setpoints", SETPOINTS, "Approved setpoints from commissioning", by, { change: "LB-0001" });
  writeVersion(db, sec("safety"), "Safety rules and LOTO points", { items: [
    { id: "s1", text: "Lock out the filler infeed before opening the guard", done: false },
    { id: "s2", text: "Verify zero energy at the pneumatic dump valve", done: false }] }, "Approved safety rules", by, { change: "LB-0001" });
  db.ref = 1;
  const free = await createFreePage(db, "plant-akron", "Night shift handbook", BOSS, { sections: ["notes", "how_to"] });
  const notes = db.sections.find((s) => s.page_id === free.id && s.type === "notes")!;
  writeVersion(db, notes, "Notes", { text: "Hand over on the whiteboard and in the shift handover page.\nCall the on-call controls engineer before restarting after a servo fault." }, "First draft", BOSS);
  // A change from the quality spec owners that is waiting on Controls, so "Waiting for you" is not empty.
  const qs = sec("settings");
  const next = JSON.parse(JSON.stringify(SETPOINTS)) as typeof SETPOINTS;
  next.rows[0].cells.value = "505";
  const req = teams().filter((t) => ["Controls", "Production", "Quality"].includes(t.name));
  const when = new Date(Date.now() - 5 * 3600_000).toISOString();
  const id = "seed-change-1";
  db.ref += 1;
  db.changes.push({
    id, plant_id: "plant-akron", ref: `LB-${String(db.ref).padStart(4, "0")}`, kind: "edit", section_id: qs.id, page_id: p.id, section_type: "settings", status: "in_review",
    title: `${p.title}: ${qs.title}`, proposed_title: qs.title, proposed_content: next, base_version: qs.version, reason: "The 500 ml bottle wall is thinner: raise the fill volume by 3 ml",
    impact: { lines: ["Filler line 1"], machines: ["Filler PLC cell"], shifts: ["day", "evening", "night"] }, effective_on: null, ticket_id: null, project_id: null,
    moc_ref: "MOC-0001", attachments: [], required: req.map((t) => ({ id: t.id, name: t.name })), round: 1, requested_by: "u-maria", requested_by_name: "Maria Gomez",
    created_at: when, submitted_at: when, decided_at: null, published_at: null, published_version: null, closed_reason: null, updated_at: when,
  });
  db.events.push({ id: newId(), change_id: id, kind: "state", body: `Submitted for review by ${req.map((t) => t.name).join(", ")}`, by_id: "u-maria", by_name: "Maria Gomez", created_at: when });
  const quality = req.find((t) => t.name === "Quality");
  if (quality) db.decisions.push({ change_id: id, round: 1, team_id: quality.id, decision: "approve", comment: "Within the product spec", by_name: "Lena Fischer", created_at: when });
  return true;
}

// ---- pages and sections -----------------------------------------------------------------------------------------------

const LINE_TEMPLATE = ["announcements", "contacts", "shift_pattern", "settings", "recipe", "safety", "quality_spec", "sop_steps", "how_to", "lessons", "links"];
const MACHINE_TEMPLATE = ["contacts", "settings", "recipe", "safety", "quality_spec", "plc_version", "substitution", "bom", "how_to", "lessons", "links"];
const PLANT_TEMPLATE = ["announcements", "contacts", "shift_pattern", "safety", "how_to", "links"];

function addTemplate(db: Db, pageId: string, keys: string[], links: { label: string; url: string }[], by: Actor): void {
  keys.forEach((k, i) => {
    const t = TYPE_BY_KEY[k];
    const s: SectionRec = { id: newId(), page_id: pageId, position: i, type: k, title: t.label, content_kind: t.content_kind, content: emptyContent(t.content_kind), version: 0, updated_by_name: null, updated_at: nowIso() };
    db.sections.push(s);
    if (k === "links" && links.length) writeVersion(db, s, t.label, { items: links.map((l) => ({ id: newId(), label: l.label, kind: "url", ref: "", url: l.url })) }, "Template: live links", { id: "tpl", name: "Racklore template" });
  });
  void by;
}

async function placeOf(opts: { plant_id?: string; line_id?: string; machine_id?: string }): Promise<{ plant_id: string; line_id: string | null; path: PathItem[] }> {
  if (opts.machine_id) {
    const m = await getMachine(opts.machine_id); const l = await getLine(m.line_id); const p = await getPlant(l.plant_id);
    return { plant_id: p.id, line_id: l.id, path: [{ kind: "plant", id: p.id, name: p.name }, { kind: "line", id: l.id, name: l.name }, { kind: "machine", id: m.id, name: m.name }] };
  }
  if (opts.line_id) {
    const l = await getLine(opts.line_id); const p = await getPlant(l.plant_id);
    return { plant_id: p.id, line_id: l.id, path: [{ kind: "plant", id: p.id, name: p.name }, { kind: "line", id: l.id, name: l.name }] };
  }
  const p = await getPlant(opts.plant_id!);
  return { plant_id: p.id, line_id: null, path: [{ kind: "plant", id: p.id, name: p.name }] };
}

async function ensurePage(db: Db, by: Actor, opts: { plant_id?: string; line_id?: string; machine_id?: string }): Promise<PageRec> {
  const kind: PageKind = opts.machine_id ? "machine" : opts.line_id ? "line" : "plant";
  const found = db.pages.find((p) => p.kind === kind && (kind === "machine" ? p.machine_id === opts.machine_id : kind === "line" ? p.line_id === opts.line_id : p.plant_id === opts.plant_id));
  if (found) return found;
  const place = await placeOf(opts);
  const last = place.path[place.path.length - 1];
  const owner = kind === "line" ? loadRoutingConfig().line_owners[opts.line_id!] ?? null : null;
  const page: PageRec = {
    id: newId(), plant_id: place.plant_id, line_id: kind === "plant" ? null : place.line_id, machine_id: opts.machine_id ?? null, kind,
    title: `${last.name} ${kind === "plant" ? "book" : kind === "line" ? "line book" : "machine book"}`, owner_id: owner?.id ?? null, owner_name: owner?.name ?? null,
    restricted: false, viewers: [], archived: false, created_by_name: by.name, created_at: nowIso(), updated_at: nowIso(),
  };
  db.pages.push(page);
  if (kind === "plant") addTemplate(db, page.id, PLANT_TEMPLATE, [], by);
  else if (kind === "line") addTemplate(db, page.id, LINE_TEMPLATE, [{ label: "Line setup (live)", url: `/lines/${opts.line_id}/setup` }, { label: "Line main", url: `/lines/${opts.line_id}/hub` }, { label: "Tickets", url: "/tickets" }, { label: "Projects", url: `/lines/${opts.line_id}/projects` }], by);
  else addTemplate(db, page.id, MACHINE_TEMPLATE, [{ label: "Machine record (live)", url: `/machines/${opts.machine_id}/record` }, { label: "Tickets", url: "/tickets" }], by);
  return page;
}

async function createFreePage(db: Db, plantId: string, title: string, by: Actor, o: { restricted?: boolean; viewers?: string[]; sections?: string[] } = {}): Promise<PageRec> {
  const t = title.trim();
  if (!t || t.length > 200) throw new BookError("BOOK_CONTENT_INVALID", "A page title is 1 to 200 characters.");
  const place = await placeOf({ plant_id: plantId });
  const page: PageRec = { id: newId(), plant_id: place.plant_id, line_id: null, machine_id: null, kind: "free", title: t, owner_id: by.id, owner_name: by.name, restricted: !!o.restricted, viewers: o.viewers ?? [], archived: false, created_by_name: by.name, created_at: nowIso(), updated_at: nowIso() };
  db.pages.push(page);
  addTemplate(db, page.id, (o.sections ?? ["notes"]).filter((k) => TYPE_BY_KEY[k]).slice(0, 10), [], by);
  return page;
}

function writeVersion(db: Db, s: SectionRec, title: string, content: Content, summary: string, by: Actor, o: { change?: string; reverted_to?: number } = {}): number {
  const v = s.version + 1;
  db.versions.push({ section_id: s.id, version: v, title, content, summary, by_name: by.name, created_at: nowIso(), change_id: o.change ?? null, reverted_to: o.reverted_to ?? null });
  s.title = title; s.content = content; s.version = v; s.updated_by_name = by.name; s.updated_at = nowIso();
  const pg = db.pages.find((p) => p.id === s.page_id); if (pg) pg.updated_at = nowIso();
  return v;
}

const canSeePage = (p: PageRec, actor: Actor): boolean => !p.restricted || p.owner_id === actor.id || p.viewers.includes(actor.id) || actor.id === BOSS.id || actor.id === ME.id;
const pageOr404 = (db: Db, id: string, actor: Actor): PageRec => {
  const p = db.pages.find((x) => x.id === id);
  if (!p || !canSeePage(p, actor)) throw new BookError("NOT_FOUND", "That page does not exist, or you cannot open it.");
  return p;
};
const sectionOr404 = (db: Db, id: string): SectionRec => { const s = db.sections.find((x) => x.id === id); if (!s) throw new BookError("NOT_FOUND", "That section does not exist."); return s; };
const changeOr404 = (db: Db, id: string): ChangeRec => { const c = db.changes.find((x) => x.id === id); if (!c) throw new BookError("NOT_FOUND", "That change request does not exist."); return c; };

function unackCount(db: Db, filter: (a: AckDb) => boolean): number {
  return new Set(db.acks.filter((a) => a.required && !a.acked_at && filter(a)).map((a) => a.user_id)).size;
}

async function pathOf(p: PageRec): Promise<PathItem[]> {
  try { return (await placeOf({ plant_id: p.plant_id, line_id: p.line_id ?? undefined, machine_id: p.machine_id ?? undefined })).path; } catch { return []; }
}

async function summary(db: Db, p: PageRec): Promise<PageSummary> {
  const path = p.kind === "free" ? (await pathOf({ ...p, line_id: null, machine_id: null })) : await pathOf(p);
  return { id: p.id, plant_id: p.plant_id, line_id: p.line_id, machine_id: p.machine_id, kind: p.kind, title: p.title, owner_id: p.owner_id, owner_name: p.owner_name,
    restricted: p.restricted, archived: p.archived, path, created_by_name: p.created_by_name, created_at: p.created_at, updated_at: p.updated_at,
    unacknowledged: unackCount(db, (a) => a.page_id === p.id), section_count: db.sections.filter((s) => s.page_id === p.id).length };
}

function sectionOut(db: Db, s: SectionRec): Section {
  const r = rules(db)[s.type];
  return { id: s.id, page_id: s.page_id, position: s.position, type: s.type, title: s.title, content_kind: s.content_kind, content: s.content, version: s.version,
    controlled: !!r?.controlled, ack: !!r?.ack, team_names: (r?.team_ids ?? []).map((i) => teams().find((t) => t.id === i)?.name ?? "").filter(Boolean),
    updated_by_name: s.updated_by_name, updated_at: s.updated_at, open_changes: db.changes.filter((c) => c.section_id === s.id && ["draft", "in_review", "changes_requested", "approved"].includes(c.status)).length };
}

async function pageOut(db: Db, p: PageRec): Promise<Page> {
  await publishDue(db);
  const sections = db.sections.filter((s) => s.page_id === p.id).sort((a, b) => a.position - b.position).map((s) => sectionOut(db, s));
  return { ...(await summary(db, p)), viewers: p.viewers, sections };
}

// ---- change requests --------------------------------------------------------------------------------------------------

function evalFor(db: Db, c: ChangeRec) {
  return evaluate(c.required, db.decisions.filter((d) => d.change_id === c.id && d.round === c.round));
}

function changeSummary(db: Db, c: ChangeRec, actor: Actor): ChangeSummary {
  const ev = evalFor(db, c);
  const mine = myTeamIds(actor);
  const sec = c.section_id ? db.sections.find((s) => s.id === c.section_id) : null;
  const pg = c.page_id ? db.pages.find((p) => p.id === c.page_id) : null;
  return {
    id: c.id, plant_id: c.plant_id, ref: c.ref, kind: c.kind, section_id: c.section_id, page_id: c.page_id, page_title: pg?.title ?? null, section_title: sec?.title ?? null,
    section_type: c.section_type, section_label: typeLabel(c.section_type), status: c.status, title: c.title, reason: c.reason, base_version: c.base_version,
    current_version: sec?.version ?? null, effective_on: c.effective_on, impact: c.impact, ticket_id: c.ticket_id, project_id: c.project_id, moc_id: c.moc_ref ? `moc-${c.moc_ref}` : null,
    moc_ref: c.moc_ref, moc_status: c.moc_ref ? (c.status === "published" || c.status === "approved" ? "approved" : c.status === "rejected" ? "rejected" : "review") : null,
    attachments: c.attachments, round: c.round, requested_by: c.requested_by, requested_by_name: c.requested_by_name, created_at: c.created_at, submitted_at: c.submitted_at,
    decided_at: c.decided_at, published_at: c.published_at, published_version: c.published_version, closed_reason: c.closed_reason, updated_at: c.updated_at,
    teams: ev.teams.map((t) => ({ ...t, mine: mine.has(t.team_id) })), approval: ev.state, pending: ev.pending,
    waiting_for_me: c.status === "in_review" && c.requested_by !== actor.id && ev.teams.some((t) => t.state === "pending" && mine.has(t.team_id)), mine: c.requested_by === actor.id,
  };
}

function changeDetail(db: Db, c: ChangeRec, actor: Actor): ChangeDetail {
  const base = changeSummary(db, c, actor);
  const sec = c.section_id ? db.sections.find((s) => s.id === c.section_id) ?? null : null;
  let diff: Diff | null = null;
  let approved: Content | null = null;
  if (sec) {
    const before = c.status === "published" ? db.versions.find((v) => v.section_id === sec.id && v.version === (c.published_version ?? 0) - 1)?.content ?? null : sec.content;
    approved = sec.content;
    diff = diffContent(sec.content_kind, before, c.proposed_content ?? sec.content);
  }
  return { ...base, events: db.events.filter((e) => e.change_id === c.id).map((e) => ({ id: e.id, kind: e.kind, body: e.body, by_id: e.by_id, by_name: e.by_name, created_at: e.created_at })),
    proposed_content: c.proposed_content, proposed_title: c.proposed_title, content_kind: sec?.content_kind ?? null, approved_content: approved, diff,
    stale: !!sec && !["published", "rejected", "withdrawn"].includes(c.status) && sec.version !== c.base_version };
}

const logEvent = (db: Db, change_id: string, kind: "comment" | "state", body: string, by: Actor) => db.events.push({ id: newId(), change_id, kind, body, by_id: by.id, by_name: by.name, created_at: nowIso() });
const nextRef = (db: Db) => `LB-${String(++db.ref).padStart(4, "0")}`;

async function publishDue(db: Db): Promise<number> {
  let n = 0;
  for (const c of db.changes) {
    if (c.status === "approved" && c.effective_on && publishState(c.effective_on, todayStr()) === "publish") { publish(db, c, { id: c.requested_by, name: c.requested_by_name }); n++; }
  }
  return n;
}

function publish(db: Db, c: ChangeRec, by: Actor): void {
  if (c.kind === "make_general") {
    db.overrides[c.section_type] = { ...(db.overrides[c.section_type] ?? {}), controlled: false };
    c.status = "published"; c.published_at = nowIso(); c.updated_at = nowIso();
    logEvent(db, c.id, "state", `${typeLabel(c.section_type)} is now a General section type`, by);
    return;
  }
  const sec = sectionOr404(db, c.section_id!);
  if (sec.version !== c.base_version) {   // another approved change went first: never overwrite it silently
    c.status = "changes_requested"; c.updated_at = nowIso();
    logEvent(db, c.id, "state", `Version ${sec.version} was published while this was in review. Update the proposal against it and resubmit; the teams approve again.`, by);
    return;
  }
  const v = writeVersion(db, sec, c.proposed_title ?? sec.title, c.proposed_content!, (c.reason || "Approved change").slice(0, 500), { id: c.requested_by, name: c.requested_by_name }, { change: c.id });
  c.status = "published"; c.published_at = nowIso(); c.published_version = v; c.updated_at = nowIso();
  logEvent(db, c.id, "state", `Published as version ${v}`, by);
  // Notices: people on the teams that approved and the teams that own the line's machines.
  const pg = db.pages.find((p) => p.id === sec.page_id)!;
  const rule = rules(db)[sec.type];
  const ids = new Set<string>(c.required.map((r) => r.id));
  for (const o of loadRoutingConfig().owners) if (!pg.machine_id || o.machine_id === pg.machine_id) ids.add(o.team_id);
  const people = new Map<string, string>();
  for (const t of teams()) if (ids.has(t.id)) for (const m of t.member_ids) { const p = PEOPLE.find((x) => x.id === m); if (p && p.id !== c.requested_by) people.set(p.id, p.name); }
  const place = pg.kind === "free" ? pg.title : pg.title.replace(/ (line|machine) book$| book$/, "");
  for (const [uid, uname] of people) {
    if (db.acks.some((a) => a.section_id === sec.id && a.version === v && a.user_id === uid)) continue;
    db.acks.push({ id: newId(), page_id: pg.id, section_id: sec.id, line_id: pg.line_id, version: v, change_id: c.id, user_id: uid, user_name: uname, headline: `Changed: ${place} · ${sec.title}`,
      required: !!rule?.ack, created_at: nowIso(), seen_at: null, acked_at: null });
  }
}

function isAdminActor(a: Actor): boolean { return a.id === ME.id || a.id === BOSS.id; }

// ---- the service ------------------------------------------------------------------------------------------------------

const pause = (ms = 80) => new Promise((r) => setTimeout(r, ms));

export const mockBook = {
  async overview(plantId: string): Promise<Overview> {
    await pause();
    return read(async (db) => {
      const actor = getActor();
      await publishDue(db);
      const pages = await Promise.all(db.pages.filter((p) => p.plant_id === plantId && !p.archived && canSeePage(p, actor)).sort((a, b) => b.updated_at.localeCompare(a.updated_at)).map((p) => summary(db, p)));
      const visible = new Set(pages.map((p) => p.id));
      const recent = db.versions.filter((v) => { const s = db.sections.find((x) => x.id === v.section_id); return s && visible.has(s.page_id); }).sort((a, b) => b.created_at.localeCompare(a.created_at)).slice(0, 12)
        .map((v) => { const s = db.sections.find((x) => x.id === v.section_id)!; const p = db.pages.find((x) => x.id === s.page_id)!; return { section_id: s.id, page_id: p.id, page_title: p.title, section_title: s.title, version: v.version, summary: v.summary, by_name: v.by_name, created_at: v.created_at }; });
      const announcements = db.sections.filter((s) => s.type === "announcements" && s.version > 0 && visible.has(s.page_id)).sort((a, b) => b.updated_at.localeCompare(a.updated_at)).slice(0, 8)
        .map((s) => ({ section_id: s.id, page_id: s.page_id, page_title: db.pages.find((p) => p.id === s.page_id)!.title, text: String(s.content.text ?? ""), updated_at: s.updated_at, by_name: s.updated_by_name })).filter((a) => a.text.trim());
      const inReview = db.changes.filter((c) => c.plant_id === plantId && c.status === "in_review").map((c) => changeSummary(db, c, actor));
      const reminders: Reminder[] = inReview.flatMap((c) => {
        const level = reminderLevel(c.submitted_at, Date.now());
        if (level === "none") return [];
        return [{ change_id: c.id, ref: c.ref, title: c.title, level, waiting_teams: c.pending, remind: teams().filter((t) => c.pending.includes(t.name)).map((t) => PEOPLE.find((p) => p.id === t.lead_id)?.name ?? "").filter(Boolean), escalate_to: level === "escalate" ? [c.page_id ? db.pages.find((p) => p.id === c.page_id)?.owner_name ?? "" : ""].filter(Boolean) : [], submitted_at: c.submitted_at }];
      });
      return { plant_id: plantId, pages, recent, announcements, waiting_for_you: inReview.filter((c) => c.waiting_for_me), my_acks: myAcks(db, actor), reminders };
    });
  },
  async linePage(lineId: string): Promise<Page> { await pause(); return tx(async (db) => pageOut(db, await ensurePage(db, getActor(), { line_id: lineId }))); },
  async machinePage(machineId: string): Promise<Page> { await pause(); return tx(async (db) => pageOut(db, await ensurePage(db, getActor(), { machine_id: machineId }))); },
  async plantPage(plantId: string): Promise<Page> { await pause(); return tx(async (db) => pageOut(db, await ensurePage(db, getActor(), { plant_id: plantId }))); },
  async page(id: string): Promise<Page> { await pause(); return tx(async (db) => pageOut(db, pageOr404(db, id, getActor()))); },
  async createPage(plantId: string, body: { title: string; restricted?: boolean; sections?: string[] }): Promise<Page> {
    await pause(); return tx(async (db) => pageOut(db, await createFreePage(db, plantId, body.title, getActor(), body)));
  },
  async patchPage(id: string, body: { title?: string; restricted?: boolean }): Promise<Page> {
    await pause();
    return tx(async (db) => {
      const p = pageOr404(db, id, getActor());
      if (body.title !== undefined) { if (!body.title.trim() || body.title.length > 200) throw new BookError("BOOK_CONTENT_INVALID", "A page title is 1 to 200 characters."); p.title = body.title.trim(); }
      if (body.restricted !== undefined) { if (body.restricted && p.kind !== "free") throw new BookError("BOOK_CONTENT_INVALID", "Only free pages can be Restricted: plant, line and machine pages are read by everyone in the plant."); p.restricted = body.restricted; }
      p.updated_at = nowIso();
      return pageOut(db, p);
    });
  },
  async archivePage(id: string, archived: boolean): Promise<Page> {
    await pause();
    return tx(async (db) => {
      const p = pageOr404(db, id, getActor());
      if (p.kind !== "free") throw new BookError("BOOK_CONTENT_INVALID", "Only free pages can be archived: plant, line and machine pages stay.");
      p.archived = archived; p.updated_at = nowIso();
      return pageOut(db, p);
    });
  },
  async addSection(pageId: string, type: string, title?: string): Promise<Section> {
    await pause();
    return tx(async (db) => {
      pageOr404(db, pageId, getActor());
      const t = TYPE_BY_KEY[type];
      if (!t) throw new BookError("BOOK_TYPE_UNKNOWN", "That section type does not exist.");
      const s: SectionRec = { id: newId(), page_id: pageId, position: Math.max(-1, ...db.sections.filter((x) => x.page_id === pageId).map((x) => x.position)) + 1, type, title: (title ?? t.label).trim() || t.label, content_kind: t.content_kind, content: emptyContent(t.content_kind), version: 0, updated_by_name: null, updated_at: nowIso() };
      db.sections.push(s);
      return sectionOut(db, s);
    });
  },
  async saveSection(id: string, body: { content: Content; title?: string | null; base_version?: number | null; summary?: string }): Promise<Section> {
    await mockPause("book.save", 80);
    return tx(async (db) => {
      const s = sectionOr404(db, id); const r = rules(db)[s.type];
      if (r.controlled) throw new BookError("BOOK_SECTION_CONTROLLED", `${r.label} is a Controlled section: propose a change and the teams that own it approve it.`);
      if (body.base_version != null && body.base_version !== s.version) throw new BookError("BOOK_VERSION_CONFLICT", "Someone saved this section while you were editing. Reload it and apply your edit again.");
      const content = validateContent(s.content_kind, body.content);
      const title = (body.title ?? s.title).trim();
      if (!title || title.length > 200) throw new BookError("BOOK_CONTENT_INVALID", "A section title is 1 to 200 characters.");
      if (!(sameContent(content, s.content) && title === s.title)) writeVersion(db, s, title, content, body.summary || "Edited", getActor());
      return sectionOut(db, s);
    });
  },
  async revert(id: string, version: number): Promise<Section> {
    await pause();
    return tx(async (db) => {
      const s = sectionOr404(db, id); const r = rules(db)[s.type];
      if (r.controlled) throw new BookError("BOOK_SECTION_CONTROLLED", "A Controlled section is put back through a change request: propose that version.");
      const old = db.versions.find((v) => v.section_id === id && v.version === version);
      if (!old) throw new BookError("NOT_FOUND", `Version ${version} does not exist.`);
      writeVersion(db, s, old.title, old.content, `Reverted to version ${version}`, getActor(), { reverted_to: version });
      return sectionOut(db, s);
    });
  },
  async versions(id: string): Promise<Version[]> {
    await pause(40);
    return read((db) => db.versions.filter((v) => v.section_id === id).sort((a, b) => b.version - a.version).map(({ section_id, content, ...v }) => { void section_id; void content; return v; }));
  },
  async version(id: string, n: number): Promise<Section> {
    await pause(40);
    return read((db) => { const s = sectionOr404(db, id); const v = db.versions.find((x) => x.section_id === id && x.version === n); if (!v) throw new BookError("NOT_FOUND", `Version ${n} does not exist.`); return { ...sectionOut(db, s), title: v.title, content: v.content, version: v.version, updated_by_name: v.by_name, updated_at: v.created_at }; });
  },
  async diff(id: string, n: number, against?: number): Promise<Diff> {
    await pause(40);
    return read((db) => {
      const s = sectionOr404(db, id);
      const cur = db.versions.find((v) => v.section_id === id && v.version === n);
      const prev = db.versions.find((v) => v.section_id === id && v.version === (against ?? n - 1));
      if (!cur) throw new BookError("NOT_FOUND", `Version ${n} does not exist.`);
      return { ...diffContent(s.content_kind, prev?.content ?? null, cur.content), from_version: prev?.version ?? null, to_version: n };
    });
  },
  async propose(sectionId: string, body: ChangeIn): Promise<ChangeDetail> {
    await pause();
    return tx(async (db) => {
      const actor = getActor();
      const s = sectionOr404(db, sectionId); const r = rules(db)[s.type];
      if (!r.controlled) throw new BookError("BOOK_SECTION_GENERAL", `${r.label} is a General section: edit it directly, it saves at once.`);
      const content = validateContent(s.content_kind, body.content);
      const title = (body.title ?? s.title).trim();
      if (sameContent(content, s.content) && title === s.title) throw new BookError("BOOK_NO_CHANGE", "Nothing differs from the approved version.");
      const pg = db.pages.find((p) => p.id === s.page_id)!;
      const c: ChangeRec = {
        id: newId(), plant_id: pg.plant_id, ref: nextRef(db), kind: "edit", section_id: s.id, page_id: pg.id, section_type: s.type, status: "draft", title: `${pg.title}: ${title}`.slice(0, 300),
        proposed_title: title, proposed_content: content, base_version: s.version, reason: body.reason.trim(), impact: body.impact ?? { lines: [], machines: [], shifts: [] },
        effective_on: body.effective_on || null, ticket_id: body.ticket_id ?? null, project_id: body.project_id ?? null, moc_ref: null, attachments: body.attachments ?? [], required: [], round: 1,
        requested_by: actor.id, requested_by_name: actor.name, created_at: nowIso(), submitted_at: null, decided_at: null, published_at: null, published_version: null, closed_reason: null, updated_at: nowIso(),
      };
      db.changes.push(c);
      logEvent(db, c.id, "state", "Draft started", actor);
      if (body.submit) submit(db, c, actor);
      return changeDetail(db, c, actor);
    });
  },
  async changes(plantId: string, f: { status?: string; waiting_for_me?: boolean; mine?: boolean; page_id?: string; line_id?: string } = {}): Promise<ChangeSummary[]> {
    await pause(40);
    return read(async (db) => {
      const actor = getActor();
      await publishDue(db);
      let list = db.changes.filter((c) => c.plant_id === plantId);
      if (f.status === "open") list = list.filter((c) => ["draft", "in_review", "changes_requested", "approved"].includes(c.status));
      else if (f.status) list = list.filter((c) => c.status === f.status);
      if (f.page_id) list = list.filter((c) => c.page_id === f.page_id);
      if (f.line_id) list = list.filter((c) => db.pages.find((p) => p.id === c.page_id)?.line_id === f.line_id);
      if (f.mine) list = list.filter((c) => c.requested_by === actor.id);
      const out = list.sort((a, b) => b.updated_at.localeCompare(a.updated_at)).map((c) => changeSummary(db, c, actor));
      return f.waiting_for_me ? out.filter((c) => c.waiting_for_me) : out;
    });
  },
  async change(id: string): Promise<ChangeDetail> { await pause(40); return read((db) => changeDetail(db, changeOr404(db, id), getActor())); },
  async patchChange(id: string, body: Partial<ChangeIn>): Promise<ChangeDetail> {
    await pause();
    return tx((db) => {
      const actor = getActor(); const c = changeOr404(db, id);
      if (c.requested_by !== actor.id) throw new BookError("BOOK_NOT_YOURS", "Only the person who asked for this change can do that.");
      if (!["draft", "changes_requested"].includes(c.status)) throw new BookError("BOOK_BAD_STATE", `This request is ${c.status.replace("_", " ")}; only a draft can be edited.`);
      const s = sectionOr404(db, c.section_id!);
      if (body.content) c.proposed_content = validateContent(s.content_kind, body.content);
      if (body.title) c.proposed_title = body.title.trim();
      if (body.reason !== undefined) c.reason = body.reason.trim();
      if (body.impact) c.impact = body.impact;
      if (body.effective_on !== undefined) c.effective_on = body.effective_on || null;
      if (body.attachments) c.attachments = body.attachments;
      c.updated_at = nowIso();
      return changeDetail(db, c, actor);
    });
  },
  async submit(id: string): Promise<ChangeDetail> {
    await pause();
    return tx((db) => { const actor = getActor(); const c = changeOr404(db, id); submit(db, c, actor); return changeDetail(db, c, actor); });
  },
  async withdraw(id: string, reason = ""): Promise<ChangeDetail> {
    await pause();
    return tx((db) => {
      const actor = getActor(); const c = changeOr404(db, id);
      if (c.requested_by !== actor.id) throw new BookError("BOOK_NOT_YOURS", "Only the person who asked for this change can do that.");
      if (!["draft", "in_review", "changes_requested"].includes(c.status)) throw new BookError("BOOK_BAD_STATE", `This request is ${c.status.replace("_", " ")}; it cannot be withdrawn.`);
      c.status = "withdrawn"; c.closed_reason = reason.trim() || "Withdrawn by the requester"; c.updated_at = nowIso();
      logEvent(db, c.id, "state", "Withdrawn" + (reason.trim() ? `: ${reason.trim()}` : ""), actor);
      return changeDetail(db, c, actor);
    });
  },
  async comment(id: string, text: string): Promise<ChangeDetail> {
    await pause(40);
    return tx((db) => {
      const actor = getActor(); const c = changeOr404(db, id); const t = text.trim();
      if (!t || t.length > 4000) throw new BookError("BOOK_CONTENT_INVALID", "A comment is 1 to 4000 characters.");
      logEvent(db, c.id, "comment", t, actor);
      return changeDetail(db, c, actor);
    });
  },
  async decide(id: string, teamId: string, decision: "approve" | "reject" | "changes", comment = ""): Promise<ChangeDetail> {
    await pause();
    return tx((db) => {
      const actor = getActor(); const c = changeOr404(db, id);
      if (c.status !== "in_review") throw new BookError("BOOK_BAD_STATE", `This request is ${c.status.replace("_", " ")}, so it cannot be decided now.`);
      const team = c.required.find((t) => t.id === teamId);
      if (!team) throw new BookError("BOOK_NOT_AN_APPROVER", "That team does not approve this change.");
      const note = comment.trim();
      if (decision !== "approve" && !note) throw new BookError("BOOK_REASON_REQUIRED", "Give the reason (reject) or say what to change (changes requested).");
      const full = teams().find((t) => t.id === teamId);
      const why = canDecide({ userId: actor.id, requesterId: c.requested_by, onTeam: !!full?.member_ids.includes(actor.id), teamHasPeople: !!full?.member_ids.length, isAdmin: isAdminActor(actor) });
      if (why) throw new BookError(actor.id === c.requested_by ? "BOOK_OWN_CHANGE" : "BOOK_NOT_AN_APPROVER", why);
      db.decisions.push({ change_id: c.id, round: c.round, team_id: teamId, decision, comment: note || null, by_name: actor.name, created_at: nowIso() });
      logEvent(db, c.id, "state", `${team.name} ${{ approve: "approved", reject: "rejected", changes: "asked for changes" }[decision]}${note ? `: ${note}` : ""}`, actor);
      const ev = evalFor(db, c);
      c.updated_at = nowIso();
      if (ev.state === "rejected") { c.status = "rejected"; c.decided_at = nowIso(); c.closed_reason = note; }
      else if (ev.state === "changes") c.status = "changes_requested";
      else if (ev.state === "approved") {
        c.status = "approved"; c.decided_at = nowIso();
        logEvent(db, c.id, "state", "Every required team approved", actor);
        if (publishState(c.effective_on, todayStr()) === "publish") publish(db, c, actor);
      }
      return changeDetail(db, c, actor);
    });
  },
  async myAcks(all = false): Promise<Ack[]> { await pause(30); return read((db) => myAcks(db, getActor(), all)); },
  async ack(id: string): Promise<Ack> {
    await pause(30);
    return tx((db) => {
      const a = db.acks.find((x) => x.id === id && x.user_id === getActor().id);
      if (!a) throw new BookError("NOT_FOUND", "That notice is not yours.");
      a.acked_at ??= nowIso(); a.seen_at ??= nowIso();
      return stripAck(a);
    });
  },
  async unacknowledged(lineId: string): Promise<Unacknowledged> {
    await pause(30);
    return read((db) => {
      const items = db.acks.filter((a) => a.required && !a.acked_at && a.line_id === lineId);
      return { count: new Set(items.map((a) => a.user_id)).size, people: [...new Set(items.map((a) => a.user_name))].sort(), items: items.map((a) => ({ user_id: a.user_id, user_name: a.user_name, headline: a.headline, since: a.created_at })) };
    });
  },
  async settings(plantId: string): Promise<Settings> {
    await pause(30);
    return read((db) => {
      const ts = teams();
      return { plant_id: plantId, source: RULES_SOURCE, teams: ts.map((t) => ({ id: t.id, name: t.name })),
        types: SECTION_TYPES.map((t) => { const r = resolveType(t.key, db.overrides, ts); return { key: r.key, label: r.label, content_kind: r.content_kind, controlled: r.controlled, team_ids: r.team_ids, team_names: r.team_ids.map((i) => ts.find((x) => x.id === i)?.name ?? ""), ack: r.ack, hint: r.hint }; }) };
    });
  },
  async setType(plantId: string, key: string, patch: { controlled?: boolean; team_ids?: string[]; ack?: boolean }): Promise<Settings> {
    await pause(40);
    await tx((db) => {
      if (!isAdminActor(getActor())) throw new BookError("FORBIDDEN", "Only owners and admins can change which sections are controlled.");
      const cur = rules(db)[key];
      if (!cur) throw new BookError("BOOK_TYPE_UNKNOWN", "That section type does not exist.");
      checkMatrixEdit(patch.controlled, cur.controlled);
      const o = { ...(db.overrides[key] ?? {}) };
      if (patch.controlled !== undefined) o.controlled = patch.controlled;
      if (patch.team_ids) o.team_ids = patch.team_ids;
      if (patch.ack !== undefined) o.ack = patch.ack;
      if ((o.controlled ?? cur.controlled) && !(o.team_ids ?? cur.team_ids).length) throw new BookError("BOOK_NO_APPROVERS", "A Controlled section type needs at least one approving team.");
      db.overrides[key] = o;
    });
    return mockBook.settings(plantId);
  },
  async makeGeneral(plantId: string, key: string, reason: string): Promise<ChangeDetail> {
    await pause();
    return tx((db) => {
      const actor = getActor();
      if (!isAdminActor(actor)) throw new BookError("FORBIDDEN", "Only owners and admins can ask to make a section type General.");
      const r = rules(db)[key];
      if (!r) throw new BookError("BOOK_TYPE_UNKNOWN", "That section type does not exist.");
      if (!r.controlled) throw new BookError("BOOK_SECTION_GENERAL", `${r.label} is already General.`);
      if (!reason.trim()) throw new BookError("BOOK_REASON_REQUIRED", "Say why it should stop needing approval.");
      const dup = db.changes.find((c) => c.kind === "make_general" && c.section_type === key && c.status === "in_review");
      if (dup) return changeDetail(db, dup, actor);
      const req = requiredTeams(r, teams());
      if (!req.length) throw new BookError("BOOK_NO_APPROVERS", `No team is set to approve ${r.label}.`);
      const c: ChangeRec = { id: newId(), plant_id: plantId, ref: nextRef(db), kind: "make_general", section_id: null, page_id: null, section_type: key, status: "in_review", title: `Make ${r.label} a General section type`,
        proposed_title: null, proposed_content: null, base_version: 0, reason: reason.trim(), impact: {}, effective_on: null, ticket_id: null, project_id: null, moc_ref: null, attachments: [], required: req, round: 1,
        requested_by: actor.id, requested_by_name: actor.name, created_at: nowIso(), submitted_at: nowIso(), decided_at: null, published_at: null, published_version: null, closed_reason: null, updated_at: nowIso() };
      db.changes.push(c);
      logEvent(db, c.id, "state", "Submitted for review by " + req.map((t) => t.name).join(", "), actor);
      return changeDetail(db, c, actor);
    });
  },
  async search(plantId: string, q: string): Promise<SearchHit[]> {
    await pause(30);
    return read((db) => {
      const term = q.trim();
      if (term.length < 2) return [];
      const actor = getActor(); const low = term.toLowerCase();
      const pages = db.pages.filter((p) => p.plant_id === plantId && !p.archived && canSeePage(p, actor));
      const out: SearchHit[] = pages.filter((p) => p.title.toLowerCase().includes(low)).map((p) => ({ type: "page", page_id: p.id, section_id: null, page_title: p.title, section_title: null, snippet: p.title }));
      for (const s of db.sections) {
        const p = pages.find((x) => x.id === s.page_id);
        if (!p || s.version === 0) continue;
        const text = contentText(s.content_kind, s.content);
        if (text.toLowerCase().includes(low) || s.title.toLowerCase().includes(low)) out.push({ type: "section", page_id: p.id, section_id: s.id, page_title: p.title, section_title: s.title, snippet: snippet(text || s.title, term) });
      }
      return out.slice(0, 40);
    });
  },
  async keyFacts(pageId: string): Promise<KeyFacts> {
    await pause(30);
    return read((db) => {
      const p = pageOr404(db, pageId, getActor());
      const secs = db.sections.filter((s) => s.page_id === p.id);
      const first = (t: string): string | null => { const s = secs.find((x) => x.type === t); if (!s || s.version === 0) return null; const txt = contentText(s.content_kind, s.content).trim(); return txt ? txt.split("\n")[0].slice(0, 160) : null; };
      const people = ((secs.find((s) => s.type === "contacts")?.content.people ?? []) as { name: string; shift?: string }[]).slice(0, 3);
      const open = db.changes.filter((c) => c.page_id === p.id && ["draft", "in_review", "changes_requested", "approved"].includes(c.status)).length;
      const un = unackCount(db, (a) => a.page_id === p.id);
      const facts: Fact[] = [
        { key: "owner", label: "Owner", value: p.owner_name }, { key: "shift_contacts", label: "Shift contacts", value: people.map((c) => (c.shift ? `${c.name} (${c.shift})` : c.name)).join("; ") || null },
        { key: "recipe", label: "Current recipe", value: first("recipe") }, { key: "settings", label: "Key setpoint", value: first("settings") }, { key: "safety", label: "Safety notes", value: first("safety") },
        { key: "quality", label: "Quality limits", value: first("quality_spec") }, { key: "open_changes", label: "Open change requests", value: String(open) }, { key: "unacknowledged", label: "Not yet acknowledged", value: String(un) },
      ];
      return { page_id: p.id, title: p.title, facts, updated_at: p.updated_at, unacknowledged: un, open_changes: open };
    });
  },
  async auditRows(plantId: string, pageId?: string): Promise<{ head: string[]; rows: string[][] }> {
    await pause(30);
    return read((db) => {
      const pages = new Map(db.pages.filter((p) => p.plant_id === plantId && (!pageId || p.id === pageId)).map((p) => [p.id, p]));
      const rows: { at: string; cells: string[] }[] = [];
      for (const v of db.versions) {
        const s = db.sections.find((x) => x.id === v.section_id); const p = s ? pages.get(s.page_id) : undefined;
        if (!s || !p) continue;
        const ch = v.change_id ? db.changes.find((c) => c.id === v.change_id)?.ref ?? v.change_id : "";
        rows.push({ at: v.created_at, cells: [v.created_at, p.title, s.title, ch ? "Published (approved change)" : v.reverted_to ? "Reverted" : "Saved (general edit)", String(v.version), v.by_name, v.summary, ch] });
      }
      for (const e of db.events) {
        const c = db.changes.find((x) => x.id === e.change_id); if (!c || c.plant_id !== plantId || (pageId && c.page_id !== pageId)) continue;
        rows.push({ at: e.created_at, cells: [e.created_at, c.page_id ? pages.get(c.page_id)?.title ?? "" : "(setting)", c.section_id ? db.sections.find((s) => s.id === c.section_id)?.title ?? "" : c.title, e.kind === "comment" ? "Change request: comment" : "Change request", String(c.published_version ?? ""), e.by_name, e.body, c.ref] });
      }
      return { head: AUDIT_HEAD, rows: rows.sort((a, b) => a.at.localeCompare(b.at)).map((r) => r.cells) };
    });
  },
};
export const AUDIT_HEAD = ["When (UTC)", "Page", "Section", "Event", "Version", "Who", "Detail", "Change request"];

function submit(db: Db, c: ChangeRec, actor: Actor): void {
  if (c.requested_by !== actor.id) throw new BookError("BOOK_NOT_YOURS", "Only the person who asked for this change can do that.");
  if (!["draft", "changes_requested"].includes(c.status)) throw new BookError("BOOK_BAD_STATE", `This request is ${c.status.replace("_", " ")}.`);
  if (c.kind === "edit" && !c.reason.trim()) throw new BookError("BOOK_REASON_REQUIRED", "Say why the change is needed: the approving teams read it first.");
  const r = rules(db)[c.section_type];
  const req = requiredTeams(r, teams());
  if (!req.length) throw new BookError("BOOK_NO_APPROVERS", `No team is set to approve ${r.label}. An admin picks the teams in the line book settings.`);
  const again = c.status === "changes_requested";
  if (again) c.round += 1;
  const sec = c.section_id ? sectionOr404(db, c.section_id) : null;
  if (sec) c.base_version = sec.version;
  c.required = req; c.status = "in_review"; c.submitted_at = again ? c.submitted_at : nowIso(); c.updated_at = nowIso();
  logEvent(db, c.id, "state", `${again ? "Resubmitted" : "Submitted"} for review by ${req.map((t) => t.name).join(", ")}`, actor);
  if (!c.moc_ref) {
    const pg = c.page_id ? db.pages.find((p) => p.id === c.page_id) : null;
    if (pg && pg.kind !== "plant" && pg.kind !== "free") { c.moc_ref = `MOC-${String(100 + db.ref).padStart(4, "0")}`; logEvent(db, c.id, "state", `Recorded as ${c.moc_ref} in the Management of change register.`, actor); }
    else logEvent(db, c.id, "state", "No line or machine on this page, so there is no Management of change entry; the approvals here are the record.", actor);
  }
}

function stripAck(a: AckDb): Ack { const { user_id, user_name, ...rest } = a; void user_id; void user_name; return rest; }
function myAcks(db: Db, actor: Actor, all = false): Ack[] {
  return db.acks.filter((a) => a.user_id === actor.id && (all || !a.acked_at)).sort((a, b) => Number(b.required) - Number(a.required) || b.created_at.localeCompare(a.created_at)).map(stripAck);
}

/** For the pickers: the machines of a line (names for impact). */
export async function lineMachineNames(lineId: string): Promise<string[]> { try { return (await listMachines(lineId)).map((m) => m.name); } catch { return []; } }
export async function plantLineNames(plantId: string): Promise<string[]> { try { return (await listLines(plantId)).map((l) => l.name); } catch { return []; } }
