/** Pure rules of "My wins" (brief 264): weeks, the calm moments, wording. Personal only: nothing here compares people. */
import type { Wins } from "./types";

/** ISO week key ("2026-W51", Monday to Sunday) of a date. */
export function weekKey(d: Date): string {
  const t = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()));
  const day = t.getUTCDay() || 7;
  t.setUTCDate(t.getUTCDate() + 4 - day);
  const y = t.getUTCFullYear();
  const w = Math.ceil(((t.getTime() - Date.UTC(y, 0, 1)) / 86_400_000 + 1) / 7);
  return `${y}-W${String(w).padStart(2, "0")}`;
}

/** The Monday of a week key. */
export function weekStart(key: string): Date {
  const m = /^(\d{4})-W(\d{2})$/.exec(key);
  if (!m) throw new Error(`not a week: ${key}`);
  const jan4 = new Date(Date.UTC(Number(m[1]), 0, 4));
  const monday = new Date(jan4.getTime() - ((jan4.getUTCDay() || 7) - 1) * 86_400_000);
  return new Date(monday.getTime() + (Number(m[2]) - 1) * 7 * 86_400_000);
}

export function shiftWeek(key: string, by: number): string {
  const d = new Date(weekStart(key).getTime() + by * 7 * 86_400_000);
  return weekKey(new Date(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate()));
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export function weekLabel(start: string, end: string): string {
  const a = new Date(`${start}T00:00:00Z`), b = new Date(`${end}T00:00:00Z`);
  const left = `${a.getUTCDate()}${a.getUTCMonth() === b.getUTCMonth() ? "" : ` ${MONTHS[a.getUTCMonth()]}`}`;
  return `${left} to ${b.getUTCDate()} ${MONTHS[b.getUTCMonth()]} ${b.getUTCFullYear()}`;
}

export const total = (w: Wins) => w.items.reduce((n, i) => n + i.count, 0);
export const isQuiet = (w: Wins) => total(w) === 0 && w.recovered_minutes_per_month === null;

export const minutesText = (m: number) => `${Number.isInteger(m) ? m : m.toFixed(1)} minutes a month`;

/* ---------- small moments ---------- */

export type MomentKind = "fix_verified" | "goal_hit";
export interface Moment { kind: MomentKind; text: string }

/** Plain, short, one sentence. No exclamation marks, no counts against anyone. */
export function momentText(kind: MomentKind, subject: string, minutesPerMonth?: number | null): string {
  if (kind === "fix_verified") {
    return minutesPerMonth ? `Fix verified: ${subject}. About ${minutesText(minutesPerMonth)} back on the line.` : `Fix verified: ${subject}.`;
  }
  return `Goal reached: ${subject}.`;
}

/** How long a moment stays: reduced motion gets a still line a little longer, never an animation. */
export const MOMENT_MS = 6000;

/** Which recovered projects are new to this person since they last looked (their own browser remembers). */
export function newlyVerified(w: Wins, seen: string[]): { fresh: Wins["recovered_projects"]; seen: string[] } {
  const known = new Set(seen);
  const fresh = w.recovered_projects.filter((p) => !known.has(p.href));
  return { fresh, seen: [...known, ...fresh.map((p) => p.href)].slice(-200) };
}

export const SEEN_KEY = "rl.wins.seen.v1";
export function parseSeen(raw: string | null): string[] {
  try { const v: unknown = JSON.parse(raw ?? "[]"); return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []; } catch { return []; }
}
