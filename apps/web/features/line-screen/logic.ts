/** Line-side screen (brief 251): pure rules for the status stripe, shift window, timers and burn-in drift. No I/O.
 *  Read-only: nothing in this feature writes to Racklore, a PLC, an MES or a CMMS. */
import type { Status } from "../floor/glove";

export const REFRESH_MS = 30_000;
export const STALE_AFTER_MS = 120_000;
export const DRIFT_EVERY_MS = 10 * 60_000;
export const MAIN_NUMBER_PX = 48;
export const SCREEN_TOKEN_RE = /^emb_[A-Za-z0-9_-]{8,64}$/;

export interface ScreenMachine {
  id: string; name: string; open_faults: number;
  top_title: string | null; top_code: string | null; top_severity: number | null; top_started_at: string | null;
}
export interface ScreenLine { line_id: string; line_name: string; plant_name: string; machines: ScreenMachine[]; fetched_at: string }
/** Shift figures. null = the line's token cannot read them yet: the screen says so instead of showing a made-up number. */
export interface ShiftFigures { output: number; plan: number; next_changeover: { at: string; from_product: string; to_product: string } | null }
export interface ScreenData { line: ScreenLine; shift: ShiftFigures | null; sample: boolean }

/** The token from `?t=` (or `?k=`), only when it has the shape of an embed token. */
export function tokenFrom(search: string | null | undefined): string | null {
  const p = new URLSearchParams(search ?? "");
  const t = p.get("t") ?? p.get("k");
  return t && SCREEN_TOKEN_RE.test(t) ? t : null;
}

/** Critical or high fault = stopped; any other open fault = warning; none = running. */
export function andonStatus(machines: ScreenMachine[]): Status {
  const open = machines.filter((m) => m.open_faults > 0);
  if (!open.length) return "ok";
  return open.some((m) => (m.top_severity ?? 9) <= 2) ? "stop" : "warn";
}

export const ANDON_WORD: Record<Status, string> = { ok: "RUNNING", warn: "WARNING", stop: "STOPPED", offline: "NO SIGNAL" };

/** The stop to show: worst severity first, then the longest running. */
export function currentStop(machines: ScreenMachine[]): ScreenMachine | null {
  const open = machines.filter((m) => m.open_faults > 0 && m.top_started_at);
  open.sort((a, b) => (a.top_severity ?? 9) - (b.top_severity ?? 9) || Date.parse(a.top_started_at!) - Date.parse(b.top_started_at!));
  return open[0] ?? null;
}

export function minutesSince(iso: string, now: Date): number {
  return Math.max(0, Math.floor((now.getTime() - Date.parse(iso)) / 60_000));
}

/** 8-hour shifts starting 06:00, 14:00 and 22:00 local time (the plant's own calendar is not readable with a screen token). */
export function shiftStart(now: Date): Date {
  const h = now.getHours();
  const start = new Date(now);
  start.setMinutes(0, 0, 0);
  if (h >= 22) start.setHours(22);
  else if (h >= 14) start.setHours(14);
  else if (h >= 6) start.setHours(6);
  else { start.setDate(start.getDate() - 1); start.setHours(22); }
  return start;
}

/** Minutes of stop time this shift counted from the open stops (a floor: closed stops are not readable with a screen token). */
export function openDowntimeMinutes(machines: ScreenMachine[], now: Date): number {
  const from = shiftStart(now).getTime();
  return machines.reduce((sum, m) => {
    if (!m.open_faults || !m.top_started_at) return sum;
    const began = Math.max(from, Date.parse(m.top_started_at));
    return sum + Math.max(0, Math.floor((now.getTime() - began) / 60_000));
  }, 0);
}

/** "1:05:09" for a stop that has run over an hour, "12:09" under it. */
export function timerText(startIso: string, now: Date): string {
  const s = Math.max(0, Math.floor((now.getTime() - Date.parse(startIso)) / 1000));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  const p = (n: number) => String(n).padStart(2, "0");
  return h ? `${h}:${p(m)}:${p(sec)}` : `${p(m)}:${p(sec)}`;
}

export const planPct = (output: number, plan: number): number => (plan > 0 ? Math.round((output / plan) * 100) : 0);

/** Where the content sits, in px, so no pixel stays lit for hours. Moves to a new spot every 10 minutes. */
const SPOTS: [number, number][] = [[0, 0], [14, 8], [-14, 14], [10, -10], [-12, -6], [6, 16]];
export function driftOffset(now: number): { x: number; y: number } {
  const [x, y] = SPOTS[Math.floor(now / DRIFT_EVERY_MS) % SPOTS.length];
  return { x, y };
}

export const isStale = (fetchedAt: number | null, now: number): boolean => fetchedAt === null || now - fetchedAt > STALE_AFTER_MS;

export function clockText(d: Date): string {
  return d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
}
