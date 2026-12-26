/** Line Hub (brief 121) display logic. Pure and unit-tested. Who may approve is decided on the server by fixed rules
 *  (rules.review_routing); the mock mirrors the same rules only so the screens can be seen offline. */
import type { Person, ChangeRequest, CrStatus, DiffLine, HubKind, ItemStatus, Owned, Steward, StewardIn } from "./types";

export const KIND_LABEL: Record<HubKind, string> = {
  troubleshooting: "Troubleshooting guide", sop: "SOP", drawing: "Drawing", fmea: "FMEA", settings: "Settings",
  contacts: "Contacts", pm_note: "PM note", machine_knowledge: "Machine knowledge", loto: "LOTO procedure",
  note: "Note",
};
export const KINDS = Object.keys(KIND_LABEL) as HubKind[];

export const STATUS_LABEL: Record<ItemStatus, string> = { draft: "Draft", in_review: "In review", published: "Published" };
export const CR_STATUS_LABEL: Record<CrStatus, string> = {
  open: "Waiting for review", approved: "Approved", changes_requested: "Changes requested", merged: "Merged into line main",
  closed: "Closed",
};
export const CR_TONE: Record<CrStatus, "info" | "success" | "accent" | "neutral" | "danger"> = {
  open: "info", approved: "success", changes_requested: "accent", merged: "success", closed: "neutral",
};
export const ROLE_LABEL = { owner: "Owner", backup: "Backup", reviewer: "Reviewer" } as const;

export const NO_BACKUP = "No backup steward: reviews and questions wait on one person. Add a backup.";
export const NO_OWNER = "No line owner: add an owner so changes have a named approver.";
export const OFFLINE_KEY = "racklore.line-main.v1";
export const MAX_OFFLINE = 60;

const SAFETY = /\b(loto|lock[\s-]?out|tag[\s-]?out|guard(?:s|ing|ed)?|interlock(?:s|ed)?|e[\s-]?stop|emergency[\s-]stop|light[\s-]curtain|safety[\s-](?:relay|plc|circuit|function|mat|scanner)|zero[\s-]energy|hazardous energy|safe torque off|sto)\b/gi;

/** Mirror of rules.review_routing.safety_content, for the offline mock and the "needs the owner" hint while typing. */
export function safetyWords(kind: HubKind, title: string, body: string): string[] {
  const out: string[] = kind === "loto" ? ["kind:loto"] : [];
  for (const m of `${title}\n${body}`.matchAll(SAFETY)) {
    const w = m[0].toLowerCase().replace(/\s+/g, " ");
    if (!out.includes(w)) out.push(w);
  }
  return out;
}

/** Steward warnings, same as the server's (saving without a backup is allowed, with this warning). */
export function stewardWarnings(list: Pick<StewardIn, "role">[]): string[] {
  const w: string[] = [];
  if (!list.some((s) => s.role === "owner")) w.push(NO_OWNER);
  if (!list.some((s) => s.role === "backup")) w.push(NO_BACKUP);
  return w;
}

/** Problems that stop the steward list from saving. */
export function stewardErrors(list: StewardIn[]): string[] {
  const e: string[] = [];
  if (list.filter((s) => s.role === "owner").length > 1) e.push("A line has one owner.");
  const ids = list.map((s) => s.user_id);
  if (new Set(ids).size !== ids.length) e.push("A person has one steward role per line.");
  for (const s of list) {
    if (!s.display_name.trim()) e.push("Every steward needs a name.");
    if (s.away_from && s.away_until && s.away_until < s.away_from) e.push(`${s.display_name}: away until is before away from.`);
  }
  return [...new Set(e)];
}

export function isAway(s: Pick<StewardIn, "away_from" | "away_until">, today: string): boolean {
  if (!s.away_from && !s.away_until) return false;
  return (s.away_from ?? "0000-01-01") <= today && today <= (s.away_until ?? "9999-12-31");
}

export function awayLabel(s: Pick<Steward, "away_from" | "away_until" | "away_today">): string | null {
  if (!s.away_from && !s.away_until) return null;
  const until = s.away_until ? `until ${shortDate(s.away_until)}` : "until further notice";
  return s.away_today ? `Away ${until}` : `Away from ${shortDate(s.away_from ?? s.away_until ?? "")}`;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function shortDate(iso: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  return m ? `${MONTHS[Number(m[2]) - 1]} ${Number(m[3])}` : iso;
}

export function whenLabel(iso: string | null): string {
  if (!iso) return "";
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(iso);
  return m ? `${shortDate(iso)}, ${m[4]}:${m[5]} UTC` : shortDate(iso);
}

export function diffStats(diff: DiffLine[]): { added: number; removed: number } {
  return { added: diff.filter((d) => d.op === "+").length, removed: diff.filter((d) => d.op === "-").length };
}

export function diffSummary(s: ChangeRequest["diff_summary"]): string {
  const parts = [`${s.items} ${s.items === 1 ? "item" : "items"}`];
  if (s.new) parts.push(`${s.new} new`);
  parts.push(`+${s.added} −${s.removed} lines`);
  return parts.join(" · ");
}

/** A readable line diff (LCS), the same shape the server sends. Used by the mock and the suggest-edit preview. */
export function lineDiff(before: string | null, after: string | null): DiffLine[] {
  const a = before ? before.split("\n") : [];
  const b = after ? after.split("\n") : [];
  const n = a.length, m = b.length;
  const L: number[][] = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--)
    L[i][j] = a[i] === b[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  const out: DiffLine[] = [];
  let i = 0, j = 0;
  const minus: DiffLine[] = [], plus: DiffLine[] = [];
  const flush = () => { out.push(...minus.splice(0), ...plus.splice(0)); };
  while (i < n || j < m) {
    if (i < n && j < m && a[i] === b[j]) { flush(); out.push({ op: " ", text: a[i] }); i++; j++; }
    else if (j < m && (i >= n || L[i][j + 1] >= L[i + 1][j])) { plus.push({ op: "+", text: b[j] }); j++; }
    else { minus.push({ op: "-", text: a[i] }); i++; }
  }
  flush();
  return out;
}

/** One sentence for the review card: who it is waiting on and why. */
export function routingLine(cr: Pick<ChangeRequest, "status" | "routing" | "approver_name" | "covering_for">): string {
  if (cr.status === "merged") return `Approved by ${cr.approver_name ?? "a steward"}${cr.covering_for ? ` (covering for ${cr.covering_for})` : ""}.`;
  if (cr.status === "closed") return "Closed without merging.";
  const r = cr.routing;
  if (!r) return "";
  if (r.state === "unrouted") return r.reasons.at(-1) ?? "Nobody can review this today.";
  const who = r.primary_name ?? "a steward";
  const cov = r.covering_name ? ` (covering while the owner is away)` : "";
  const safety = r.safety ? " Touches safety: needs the line owner or a safety reviewer." : "";
  return `Waiting on ${who}${cov}.${safety}`;
}

export const OWNED_LABEL: Record<Owned["kind"], string> = {
  workspace_item: "Drafts and notes", workspace_project: "Projects", change_request: "Open change requests",
  stewardship: "Stewardships",
};

export function groupOwned(items: Owned[]): { kind: Owned["kind"]; label: string; items: Owned[] }[] {
  return (Object.keys(OWNED_LABEL) as Owned["kind"][])
    .map((k) => ({ kind: k, label: OWNED_LABEL[k], items: items.filter((i) => i.kind === k) }))
    .filter((g) => g.items.length > 0);
}

export function handoverSummary(moved: Record<string, string[]>): string {
  const n = (k: string) => moved[k]?.length ?? 0;
  const parts = [
    [n("workspace_items"), "draft", "drafts"], [n("workspace_projects"), "project", "projects"],
    [n("change_requests"), "open change request", "open change requests"], [n("stewardships"), "stewardship", "stewardships"],
  ].filter(([c]) => (c as number) > 0).map(([c, one, many]) => `${c} ${(c as number) === 1 ? one : many}`);
  return parts.length ? `Moved ${parts.join(", ")}. Nothing was deleted.` : "Nothing to move. Nothing was deleted.";
}

// ---- offline copy of line main for the floor (read at 02:00 with no network) ---------------------------------

export interface OfflineEntry<T> { key: string; savedAt: string; value: T }

/** Keep the newest copy of each key, newest first, bounded. */
export function putOffline<T>(list: OfflineEntry<T>[], key: string, value: T, now: string): OfflineEntry<T>[] {
  return [{ key, savedAt: now, value }, ...list.filter((e) => e.key !== key)].slice(0, MAX_OFFLINE);
}

export function getOffline<T>(list: OfflineEntry<T>[], key: string): OfflineEntry<T> | null {
  return list.find((e) => e.key === key) ?? null;
}

export function readOfflineStore<T>(raw: string | null): OfflineEntry<T>[] {
  if (!raw) return [];
  try {
    const v = JSON.parse(raw);
    return Array.isArray(v) ? v.filter((e) => e && typeof e.key === "string" && "value" in e) : [];
  } catch {
    return [];
  }
}

/** A company member as the pickers show them: the name they gave, else their email, else the start of their id. */
export function personOf(m: { user_id: string; role: string; name?: string | null; email?: string | null }): Person {
  return { user_id: m.user_id, role: m.role, name: m.name?.trim() || m.email?.trim() || `Member ${m.user_id.slice(0, 8)}` };
}
