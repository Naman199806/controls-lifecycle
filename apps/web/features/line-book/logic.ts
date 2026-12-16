/**
 * Line book rules (brief 202), the same deterministic rules as services' store.line_book_rules, so the browser demo and the
 * API agree. A section is General (saved and published at once) or Controlled (a change request every required team approves)
 * by its TYPE, never by who edits it. No AI decides or approves anything here.
 * Source: change control per ISO 9001:2015 8.5.6 and IATF 16949 8.5.6.1; safety and lockout procedures per OSHA 29 CFR 1910.147.
 */
import type { Column, Content, ContentKind, Diff, DiffRow, Row, TeamDecision } from "./types";

export const RULES_SOURCE = "Line book approval rules: change control per ISO 9001:2015 8.5.6 and IATF 16949 8.5.6.1; safety and lockout procedures per OSHA 29 CFR 1910.147. Which teams approve is set per plant.";
export const MAX_TEXT = 20000;
export const MAX_ROWS = 200;
export const MAX_COLUMNS = 12;
export const MAX_CELL = 300;
export const REMIND_AFTER_MS = 24 * 3600_000;
export const ESCALATE_AFTER_MS = 72 * 3600_000;

export class BookError extends Error {
  constructor(public code: string, message: string) { super(message); this.name = "BookError"; }
}

export interface SectionType {
  key: string; label: string; content_kind: ContentKind; controlled: boolean; teams: string[]; ack: boolean; hint: string;
}
const T = (key: string, label: string, content_kind: ContentKind, controlled: boolean, teams: string[] = [], ack = false, hint = ""): SectionType =>
  ({ key, label, content_kind, controlled, teams, ack, hint });

export const SECTION_TYPES: SectionType[] = [
  T("announcements", "Announcements", "rich_text", false, [], false, "News for everyone on the line."),
  T("contacts", "Contacts", "contacts", false, [], false, "Who to call, by shift."),
  T("shift_pattern", "Shift pattern", "rich_text", false),
  T("notes", "Notes", "rich_text", false),
  T("how_to", "How-to tips", "rich_text", false),
  T("photos", "Photos", "gallery", false),
  T("lessons", "Lessons learned", "rich_text", false),
  T("links", "Links", "links", false, [], false, "Tickets, projects, SOPs and manuals."),
  T("faq", "FAQ", "rich_text", false),
  T("settings", "Machine settings and setpoints", "table", true, ["Controls", "Production", "Quality"], true, "Setpoints with unit, minimum and maximum."),
  T("recipe", "Recipes and changeover parameters", "table", true, ["Production", "Quality"]),
  T("safety", "Safety rules and LOTO points", "checklist", true, ["EHS", "Production"], true),
  T("quality_spec", "Quality specs and inspection limits", "table", true, ["Quality", "Engineering"]),
  T("sop_steps", "SOP steps", "checklist", true, ["Production", "Quality"], true),
  T("plc_version", "PLC and program versions", "table", true, ["Controls", "Engineering"], true),
  T("substitution", "Spare part substitutions", "table", true, ["Maintenance", "Engineering"]),
  T("bom", "Bill of materials", "table", true, ["Maintenance", "Engineering"]),
  T("rounds", "Operator round", "table", true, ["Production", "Maintenance"], false, "Checkpoints in order: clean, inspect, lubricate, tighten."),
];
export const TYPE_BY_KEY: Record<string, SectionType> = Object.fromEntries(SECTION_TYPES.map((t) => [t.key, t]));
export const typeLabel = (key: string) => TYPE_BY_KEY[key]?.label ?? key;

export interface TypeOverride { controlled?: boolean; team_ids?: string[]; ack?: boolean }
export interface TeamRef { id: string; name: string }
export interface Rule { key: string; label: string; content_kind: ContentKind; controlled: boolean; team_ids: string[]; ack: boolean; hint: string }

/** The plant's rule for a section type: defaults plus overrides, default team names resolved to the plant's team ids. */
export function resolveType(key: string, overrides: Record<string, TypeOverride>, teams: TeamRef[]): Rule {
  const base = TYPE_BY_KEY[key];
  if (!base) throw new BookError("BOOK_TYPE_UNKNOWN", "That section type does not exist.");
  const o = overrides[key] ?? {};
  const known = new Set(teams.map((t) => t.id));
  const byName = new Map(teams.map((t) => [t.name.trim().toLowerCase(), t.id]));
  const ids = o.team_ids ? o.team_ids.filter((i) => known.has(i)) : base.teams.map((n) => byName.get(n.toLowerCase())).filter((x): x is string => !!x);
  return { key, label: base.label, content_kind: base.content_kind, controlled: o.controlled ?? base.controlled, team_ids: ids, ack: o.ack ?? base.ack, hint: base.hint };
}

export const requiredTeams = (rule: Rule, teams: TeamRef[]): TeamRef[] =>
  rule.team_ids.map((i) => teams.find((t) => t.id === i)).filter((t): t is TeamRef => !!t);

/** Admins make a type Controlled at once; Controlled -> General is itself a change request. */
export function checkMatrixEdit(controlled: boolean | undefined, wasControlled: boolean): void {
  if (controlled === false && wasControlled) {
    throw new BookError("BOOK_NEEDS_APPROVAL", "Turning a Controlled section type into General needs approval from the teams that approve it today. Request it instead.");
  }
}

// ---- who decides, and what the decisions add up to ------------------------------------------------------------------

export interface DecisionRec { team_id: string; decision: "approve" | "reject" | "changes"; comment?: string | null; by_name?: string; created_at?: string }
export interface TeamStateRec { team_id: string; name: string; state: TeamDecision; by_name: string | null; comment: string | null; at: string | null }

/** All required teams must approve; any team can reject or ask for changes. A team's latest answer counts. */
export function evaluate(required: TeamRef[], decisions: DecisionRec[]): { state: "pending" | "approved" | "rejected" | "changes" | "unrouted"; teams: TeamStateRec[]; pending: string[] } {
  if (!required.length) return { state: "unrouted", teams: [], pending: [] };
  const latest = new Map<string, DecisionRec>();
  for (const d of decisions) latest.set(d.team_id, d);
  const teams = required.map((r): TeamStateRec => {
    const d = latest.get(r.id);
    return { team_id: r.id, name: r.name, state: !d ? "pending" : d.decision === "approve" ? "approved" : d.decision === "reject" ? "rejected" : "changes",
      by_name: d?.by_name ?? null, comment: d?.comment ?? null, at: d?.created_at ?? null };
  });
  const s = new Set(teams.map((t) => t.state));
  const state = s.has("rejected") ? "rejected" : s.has("changes") ? "changes" : s.size === 1 && s.has("approved") ? "approved" : "pending";
  return { state, teams, pending: teams.filter((t) => t.state === "pending").map((t) => t.name) };
}

/** null when allowed, else the reason. The requester never decides their own change; an admin decides only for a team nobody belongs to. */
export function canDecide(a: { userId: string; requesterId: string | null; onTeam: boolean; teamHasPeople: boolean; isAdmin: boolean }): string | null {
  if (a.requesterId && a.userId === a.requesterId) return "You asked for this change, so another person decides it.";
  if (a.onTeam) return null;
  if (a.isAdmin && !a.teamHasPeople) return null;
  return "Only the team's lead or members decide for the team.";
}

export const publishState = (effectiveOn: string | null, today: string): "publish" | "wait" => (!effectiveOn || effectiveOn <= today ? "publish" : "wait");

export function reminderLevel(submittedAt: string | null, now: number): "none" | "remind" | "escalate" {
  if (!submittedAt) return "none";
  const age = now - new Date(submittedAt).getTime();
  return age >= ESCALATE_AFTER_MS ? "escalate" : age >= REMIND_AFTER_MS ? "remind" : "none";
}

// ---- content --------------------------------------------------------------------------------------------------------

let idSeq = 0;
export const newId = () => `${Date.now().toString(36)}${(idSeq++).toString(36)}${Math.random().toString(36).slice(2, 6)}`;

export function emptyContent(kind: ContentKind): Content {
  switch (kind) {
    case "rich_text": return { text: "" };
    case "table": return { columns: [{ key: "name", label: "Name", unit: "" }, { key: "value", label: "Value", unit: "" }], rows: [] };
    case "contacts": return { people: [] };
    default: return { items: [] };
  }
}

const bad = (m: string) => new BookError("BOOK_CONTENT_INVALID", m);
const str = (v: unknown, hi: number, name: string): string => {
  if (v === null || v === undefined) return "";
  if (typeof v !== "string" && typeof v !== "number") throw bad(`${name} must be text`);
  const t = String(v).trim();
  if (t.length > hi) throw bad(`${name} can be up to ${hi} characters`);
  return t;
};

/** Normalise a section's content for its kind (ids added, text trimmed). Throws BookError BOOK_CONTENT_INVALID. */
export function validateContent(kind: ContentKind, content: unknown): Content {
  if (!content || typeof content !== "object") throw bad("Content must be an object");
  const c = content as Record<string, unknown>;
  if (kind === "rich_text") return { text: str(c.text, MAX_TEXT, "text") };
  if (kind === "table") {
    if (!Array.isArray(c.columns) || c.columns.length < 1 || c.columns.length > MAX_COLUMNS) throw bad(`A table has 1 to ${MAX_COLUMNS} columns`);
    const seen = new Set<string>();
    const columns: Column[] = c.columns.map((x) => {
      const key = str((x as Record<string, unknown>).key, 40, "column key");
      if (!key || seen.has(key) || key === "id") throw bad("Every column needs its own key");
      seen.add(key);
      return { key, label: str((x as Record<string, unknown>).label, 60, "column label") || key, unit: str((x as Record<string, unknown>).unit, 20, "unit") };
    });
    const rowsIn = (c.rows ?? []) as Record<string, unknown>[];
    if (!Array.isArray(rowsIn) || rowsIn.length > MAX_ROWS) throw bad(`A table has up to ${MAX_ROWS} rows`);
    const ids = new Set<string>();
    const rows: Row[] = rowsIn.map((r) => {
      const id = str(r.id, 40, "row id") || newId();
      if (ids.has(id)) throw bad("Two rows share an id");
      ids.add(id);
      const cells = (r.cells ?? {}) as Record<string, unknown>;
      return { id, cells: Object.fromEntries(columns.map((col) => [col.key, str(cells[col.key], MAX_CELL, "cell")])) };
    });
    return { columns, rows };
  }
  const field = kind === "contacts" ? "people" : "items";
  const list = (c[field] ?? []) as Record<string, unknown>[];
  if (!Array.isArray(list) || list.length > MAX_ROWS) throw bad(`A list has up to ${MAX_ROWS} entries`);
  const fields: Record<string, [string, number | "bool"][]> = {
    checklist: [["text", 300], ["done", "bool"]],
    gallery: [["name", 200], ["url", 500], ["caption", 300]],
    contacts: [["name", 120], ["role", 120], ["phone", 40], ["email", 200], ["shift", 60]],
    links: [["label", 200], ["kind", 20], ["ref", 120], ["url", 500]],
  };
  const primary: Record<string, string> = { checklist: "text", gallery: "name", contacts: "name", links: "label" };
  const ids = new Set<string>();
  const items = list.map((it) => {
    const id = str(it.id, 40, "id") || newId();
    if (ids.has(id)) throw bad("Two entries share an id");
    ids.add(id);
    const e: Record<string, unknown> = { id };
    for (const [k, hi] of fields[kind]) e[k] = hi === "bool" ? !!it[k] : str(it[k], hi, k);
    if (kind === "links" && e.kind && !["ticket", "project", "sop", "manual", "url"].includes(e.kind as string)) throw bad("A link is a ticket, project, sop, manual or url");
    if (!e[primary[kind]]) throw bad(`Every entry needs its ${primary[kind]}`);
    return e;
  });
  return { [field]: items };
}

/** All the words of a section, for search and snippets. */
export function contentText(kind: ContentKind, content: Content): string {
  if (kind === "rich_text") return String(content.text ?? "");
  if (kind === "table") {
    const cols = ((content.columns ?? []) as Column[]).map((c) => c.key);
    return ((content.rows ?? []) as Row[]).map((r) => cols.map((k) => r.cells[k] ?? "").join(" · ")).join("\n");
  }
  const list = ((kind === "contacts" ? content.people : content.items) ?? []) as Record<string, unknown>[];
  return list.map((it) => Object.entries(it).filter(([k, v]) => k !== "id" && typeof v === "string" && v).map(([, v]) => v as string).join(" · ")).join("\n");
}
export const isBlank = (kind: ContentKind, content: Content) => !contentText(kind, content).trim();
export const sameContent = (a: unknown, b: unknown) => JSON.stringify(sortKeys(a)) === JSON.stringify(sortKeys(b));
function sortKeys(v: unknown): unknown {
  if (Array.isArray(v)) return v.map(sortKeys);
  if (v && typeof v === "object") return Object.fromEntries(Object.keys(v as object).sort().map((k) => [k, sortKeys((v as Record<string, unknown>)[k])]));
  return v;
}

// ---- diff -----------------------------------------------------------------------------------------------------------

function rowsOf(kind: ContentKind, content: Content): { columns: Column[]; rows: Row[] } {
  if (kind === "table") return { columns: (content.columns ?? []) as Column[], rows: (content.rows ?? []) as Row[] };
  const list = ((kind === "contacts" ? content.people : content.items) ?? []) as Record<string, unknown>[];
  const keys: string[] = [];
  for (const it of list) for (const k of Object.keys(it)) if (k !== "id" && !keys.includes(k)) keys.push(k);
  return {
    columns: keys.map((k) => ({ key: k, label: k.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase()), unit: "" })),
    rows: list.map((it) => ({ id: String(it.id), cells: Object.fromEntries(keys.map((k) => [k, String(it[k] ?? "")])) })),
  };
}

/** Longest-common-subsequence line diff. */
function lineDiff(a: string[], b: string[]): { op: "same" | "add" | "del"; text: string }[] {
  const n = a.length, m = b.length;
  const dp = Array.from({ length: n + 1 }, () => new Array<number>(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
  const out: { op: "same" | "add" | "del"; text: string }[] = [];
  let i = 0, j = 0;
  while (i < n && j < m) {
    if (a[i] === b[j]) { out.push({ op: "same", text: a[i] }); i++; j++; }
    else if (dp[i + 1][j] >= dp[i][j + 1]) out.push({ op: "del", text: a[i++] });
    else out.push({ op: "add", text: b[j++] });
  }
  while (i < n) out.push({ op: "del", text: a[i++] });
  while (j < m) out.push({ op: "add", text: b[j++] });
  return out;
}

const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;

/** Old against new. Text by line; tables and lists by row with the changed cells marked. */
export function diffContent(kind: ContentKind, old: Content | null, next: Content): Diff {
  const before = old ?? emptyContent(kind);
  if (kind === "rich_text") {
    const lines = lineDiff(String(before.text ?? "").split(/\r?\n/).filter((_, i, a) => !(a.length === 1 && a[0] === "")), String(next.text ?? "").split(/\r?\n/).filter((_, i, a) => !(a.length === 1 && a[0] === "")));
    const added = lines.filter((l) => l.op === "add").length, removed = lines.filter((l) => l.op === "del").length;
    return { kind, changed: !!(added || removed), lines, columns: [], rows: [], summary: added || removed ? `${plural(added, "line")} added, ${removed} removed` : "No change" };
  }
  const n = rowsOf(kind, next), o = rowsOf(kind, before);
  const columns = [...n.columns, ...o.columns.filter((c) => !n.columns.some((x) => x.key === c.key))];
  const oldBy = new Map(o.rows.map((r) => [r.id, r]));
  const newIds = new Set(n.rows.map((r) => r.id));
  const rows: DiffRow[] = [];
  let changedCells = 0, added = 0, removed = 0;
  for (const r of n.rows) {
    const prev = oldBy.get(r.id);
    let rowChanged = false;
    const cells: DiffRow["cells"] = {};
    for (const c of columns) {
      const nv = r.cells[c.key] ?? "", ov = prev ? prev.cells[c.key] ?? "" : "";
      const ch = !!prev && nv !== ov;
      cells[c.key] = { old: prev ? ov : null, new: nv, changed: ch };
      rowChanged ||= ch;
      if (ch) changedCells++;
    }
    if (!prev) added++;
    rows.push({ id: r.id, status: !prev ? "added" : rowChanged ? "changed" : "same", cells });
  }
  for (const r of o.rows) {
    if (newIds.has(r.id)) continue;
    removed++;
    rows.push({ id: r.id, status: "removed", cells: Object.fromEntries(columns.map((c) => [c.key, { old: r.cells[c.key] ?? "", new: null, changed: true }])) });
  }
  const parts = [changedCells ? `${plural(changedCells, "cell")} changed` : "", added ? `${plural(added, "row")} added` : "", removed ? `${plural(removed, "row")} removed` : ""].filter(Boolean);
  return { kind, changed: !!(changedCells || added || removed), lines: [], columns, rows, summary: parts.join(", ") || "No change" };
}

export function snippet(text: string, q: string, width = 80): string {
  const i = text.toLowerCase().indexOf(q.toLowerCase());
  if (i < 0) return text.slice(0, width * 2).replace(/\n/g, " ");
  const lo = Math.max(0, i - Math.floor(width / 2));
  return (lo ? "…" : "") + text.slice(lo, lo + width * 2).replace(/\n/g, " ");
}

/** A short "who / when" text: "12 Dec, 14:05". */
export function whenText(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

export const STATUS_LABEL: Record<string, string> = {
  draft: "Draft", in_review: "In review", approved: "Approved, waiting for its date", published: "Published", rejected: "Rejected",
  changes_requested: "Changes requested", withdrawn: "Withdrawn",
};
export const TEAM_STATE_LABEL: Record<string, string> = { pending: "Waiting", approved: "Approved", rejected: "Rejected", changes: "Asked for changes" };
