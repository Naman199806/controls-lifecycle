/** Line members (brief 128): plain-words labels and the checks the form makes before it asks the server. The server
 *  and the database decide who reads what; this only helps a person fill the form and read the list. */
import type { LineMainSource, LineMember, LineMemberIn, LineMemberRole } from "./types";

export const ROLE_LABEL: Record<LineMemberRole, string> = {
  owner: "Line owner",
  engineer: "Engineer",
  maintenance: "Maintenance",
  operator: "Operator",
  viewer: "Viewer",
  contractor: "Contractor",
};

const HELP: Record<LineMemberRole, string> = {
  owner: "Runs the line: adds and removes people here, and approves changes to line main.",
  engineer: "Writes and publishes guides, SOPs and settings for this line.",
  maintenance: "Reads line main on the floor and logs work on this line's machines.",
  operator: "Reads line main at the machine; no editing.",
  viewer: "Reads line main only.",
  contractor: "Reads line main until an end date, then loses access automatically.",
};
export const roleHelp = (r: LineMemberRole): string => HELP[r];

const DAY = 86_400_000;
const ms = (iso: string) => Date.parse(`${iso.slice(0, 10)}T00:00:00Z`);

/** Calendar days from `today` to `until` (0 = ends today, negative = already ended); null without an end date. */
export function daysLeft(until: string | null, today: string): number | null {
  if (!until) return null;
  return Math.round((ms(until) - ms(today)) / DAY);
}

export type Tone = "neutral" | "warn" | "danger";

export function accessLabel(m: Pick<LineMember, "until" | "expired">, today: string): { text: string; tone: Tone } {
  const n = daysLeft(m.until, today);
  if (n === null) return { text: "No end date", tone: "neutral" };
  if (m.expired || n < 0) {
    const ago = Math.abs(n);
    return { text: `Access ended ${ago === 1 ? "yesterday" : `${ago} days ago`} (${m.until})`, tone: "danger" };
  }
  if (n === 0) return { text: "Ends today", tone: "warn" };
  if (n === 1) return { text: "Ends tomorrow", tone: "warn" };
  return { text: `Ends in ${n} days (${m.until})`, tone: n <= 14 ? "warn" : "neutral" };
}

export function addErrors(f: LineMemberIn, today: string): string[] {
  const out: string[] = [];
  if (!f.user_id) out.push("Pick a person.");
  if (!f.display_name.trim()) out.push("A name is required.");
  if (f.role === "contractor" && !f.until) out.push("A contractor needs an end date.");
  else if (f.until && f.until < today) out.push("The end date can not be in the past.");
  return out;
}

/** Active people first (by role order, then name); contractors by end date; people whose access ended last. */
export function sortMembers(list: LineMember[]): LineMember[] {
  const rank = (m: LineMember) => (m.expired ? 3 : m.role === "contractor" ? 2 : 1);
  return [...list].sort((a, b) =>
    rank(a) - rank(b)
    || (rank(a) >= 2 ? (a.until ?? "").localeCompare(b.until ?? "") : 0)
    || (a.role === "owner" ? 0 : 1) - (b.role === "owner" ? 0 : 1)
    || a.display_name.localeCompare(b.display_name));
}

/** Line main first, then drafts, whatever order they arrived in (the same order the AI and the bot read). */
export function orderSources(list: LineMainSource[]): LineMainSource[] {
  return [...list.filter((s) => s.label === "line main"), ...list.filter((s) => s.label === "draft")];
}

export function sourceBadge(s: Pick<LineMainSource, "label" | "revision">): { text: string; tone: "info" | "warn" } {
  return s.label === "draft"
    ? { text: "Draft · only you", tone: "warn" }
    : { text: `Line main${s.revision ? ` · rev ${s.revision}` : ""}`, tone: "info" };
}

/** Line main kept with a saved floor card. A card saved before brief 128 has none; that is not an error. */
export function offlineLineMain(card: { line_main?: LineMainSource[] | null }): LineMainSource[] {
  return orderSources(card.line_main ?? []);
}
