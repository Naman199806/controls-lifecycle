/**
 * Invite your team (brief 190, 330): pure rules, unit-tested. An invite carries a job and a line. The API stores them
 * and applies them on accept; the link repeats them only so the accept page can show them before joining.
 */
import { isJob, landingForJob, type Job } from "../personas/jobs";
import { landingPath, PERSONAS, type Persona } from "../personas/logic";

export const MAX_INVITES_AT_ONCE = 50;
export const ACTIVE_DAYS = 7;
const EMAIL = /^[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+$/;

/** Pulls emails out of pasted text: commas, semicolons, spaces, new lines, and "Name <a@b.com>". */
export function parseEmails(text: string): { valid: string[]; invalid: string[]; tooMany: number } {
  const valid: string[] = [];
  const invalid: string[] = [];
  const seen = new Set<string>();
  for (const raw of text.split(/[\n,;]+|\s{2,}/)) {
    const angle = /<([^>]+)>/.exec(raw);
    for (const tok of (angle ? angle[1] : raw).split(/\s+/)) {
      const t = tok.trim().replace(/^["'(]+|["')]+$/g, "");
      if (!t) continue;
      const email = t.toLowerCase();
      if (seen.has(email)) continue;
      seen.add(email);
      (EMAIL.test(email) ? valid : invalid).push(email);
    }
  }
  const tooMany = Math.max(0, valid.length - MAX_INVITES_AT_ONCE);
  return { valid: valid.slice(0, MAX_INVITES_AT_ONCE), invalid, tooMany };
}

export interface InvitePreset {
  persona: Persona; job?: Job; lineIds: string[]; by: string; company: string; companyId: string;
  /** Brief 385: the plant of their line and the lines' names, to show before they are a member. Words only. */
  plant?: string; lineNames?: string[];
}

const clip = (s: string, n = 80) => s.trim().slice(0, n);

export function buildInviteLink(origin: string, token: string, p: InvitePreset): string {
  const q = new URLSearchParams({ r: p.persona, by: clip(p.by), co: clip(p.company), cid: p.companyId });
  if (p.job) q.set("j", p.job);
  if (p.lineIds.length) q.set("l", p.lineIds.slice(0, 50).join(","));
  if (p.plant) q.set("pl", clip(p.plant));
  for (const n of (p.lineNames ?? []).slice(0, 5)) q.append("ln", clip(n));
  return `${origin.replace(/\/$/, "")}/invite/${encodeURIComponent(token)}?${q.toString()}`;
}

/** Reads the preset back. Anything missing or odd falls back to "Line owner, no lines": never trusted for access. */
export function parseInvitePreset(get: (k: string) => string | null, getAll: (k: string) => string[] = () => []): InvitePreset {
  const r = get("r");
  const persona = (PERSONAS as string[]).includes(r ?? "") ? (r as Persona) : "engineer";
  const lineIds = (get("l") ?? "").split(",").map((s) => s.trim()).filter((s) => /^[\w-]{1,80}$/.test(s)).slice(0, 50);
  const j = get("j");
  const plant = clip(get("pl") ?? "");
  const lineNames = getAll("ln").map((n) => clip(n)).filter(Boolean).slice(0, 5);
  return {
    persona, ...(isJob(j) ? { job: j } : {}), lineIds, by: clip(get("by") ?? ""), company: clip(get("co") ?? ""), companyId: clip(get("cid") ?? "", 80),
    ...(plant ? { plant } : {}), ...(lineNames.length ? { lineNames } : {}),
  };
}

/** Where the first login lands: that role's Home. */
export function firstLanding(persona: Persona, lineIds: string[], job?: Job): string {
  if (job) return landingForJob(job, lineIds[0] ?? null);
  return landingPath(persona, lineIds[0] ?? null);
}

export type InviteStatus = "invited" | "expired" | "joined" | "active";

export const STATUS_LABEL: Record<InviteStatus, string> = {
  invited: "Invited", expired: "Expired", joined: "Joined", active: "Active in last 7 days",
};

export function inviteStatus(
  s: { expiresAt?: string | null; joined: boolean; lastActiveAt?: string | null }, now = Date.now(),
): InviteStatus {
  if (s.joined) {
    const t = s.lastActiveAt ? Date.parse(s.lastActiveAt) : NaN;
    return Number.isFinite(t) && now - t <= ACTIVE_DAYS * 864e5 ? "active" : "joined";
  }
  const exp = s.expiresAt ? Date.parse(s.expiresAt) : NaN;
  return Number.isFinite(exp) && exp < now ? "expired" : "invited";
}

export interface InviteRecord {
  id: string; email: string; persona: Persona; job?: Job; lineIds: string[]; token: string; link: string; plant?: string; lineNames?: string[];
  createdAt: string; expiresAt: string; joinedAt?: string | null; lastActiveAt?: string | null;
}

/** Newest first; a new invite for the same email replaces the old one (that is what "resend" does). */
export function upsertInvite(list: InviteRecord[], rec: InviteRecord): InviteRecord[] {
  const e = rec.email.toLowerCase();
  return [rec, ...list.filter((x) => x.email.toLowerCase() !== e)].slice(0, 200);
}

/** The text a person pastes into their own mail or chat. Mirrors docs/emails/invite.md. */
export function inviteMessage(o: { by: string; company: string; roleLabel: string; link: string }): string {
  return [
    `${o.by || "A colleague"} invited you to ${o.company || "their plant"} on Racklore as ${o.roleLabel}.`,
    "",
    `Open this link, sign in and press one button to join:`,
    o.link,
    "",
    "Not expecting this? Ignore it; nothing changes until you accept.",
  ].join("\n");
}
