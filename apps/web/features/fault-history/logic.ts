/**
 * Fault history, no React (brief 242). The matching here is the demo's copy of the server rule in
 * packages/rules/src/rules/fault_match.py (same order, same limit): signed in, the server decides and this is not used.
 * Same machine + fault code, then the same model + fault code, then the same alarm text, normalised. At most 3.
 * Nothing here ranks causes or says a part is right.
 */
import { maxLen, type Schema } from "../../components/form/logic";
import type { LastFix, MatchRule, PastFix, RepeatFault, Subject } from "./types";

export const MAX_PANEL = 3;
export const REPEAT_DAYS = 30;
const MIN_ALARM_CHARS = 12;
export const RULES: MatchRule[] = ["machine_code", "model_code", "alarm_text"];

/** "SRVO-062", "srvo 062" and "SRVO062" are one code. */
export function normaliseCode(code: string | null | undefined): string | null {
  const out = (code ?? "").toUpperCase().replace(/[^A-Z0-9]/g, "");
  return out || null;
}

/** Lower case words, one space between. Null when it is too short to mean anything. */
export function normaliseAlarm(text: string | null | undefined): string | null {
  const words = (text ?? "").toLowerCase().match(/[a-z0-9]+/g) ?? [];
  const out = words.join(" ");
  return words.length < 2 && out.length < MIN_ALARM_CHARS ? null : out || null;
}

/** A written fix of the demo plant (offline only). */
export interface DemoFix extends PastFix { machine_id: string | null; model: string | null; fault_code: string | null; alarm_text: string | null }
export interface DemoSubject extends Subject { model?: string | null }

function ruleFor(s: DemoSubject, f: DemoFix): { rule: MatchRule; why: string } | null {
  const code = normaliseCode(s.faultCode);
  if (code && normaliseCode(f.fault_code) === code) {
    if (s.machineId && f.machine_id === s.machineId) return { rule: "machine_code", why: `Same machine, same fault code ${s.faultCode!.trim()}` };
    const model = (s.model ?? "").trim().toLowerCase();
    if (model && (f.model ?? "").trim().toLowerCase() === model) return { rule: "model_code", why: `Same model (${s.model!.trim()}), same fault code ${s.faultCode!.trim()}` };
  }
  const alarm = normaliseAlarm(s.alarmText);
  if (alarm && normaliseAlarm(f.alarm_text) === alarm) return { rule: "alarm_text", why: "Same alarm text" };
  return null;
}

export function matchFixes(s: DemoSubject, fixes: DemoFix[], limit = MAX_PANEL): PastFix[] {
  const found: PastFix[] = [];
  for (const f of fixes) {
    if (s.ticketId && f.ticket_id === s.ticketId) continue;
    if (!f.fix_text.trim() && !f.cause.trim()) continue;
    const hit = ruleFor(s, f);
    if (hit) found.push({ id: f.id, ticket_id: f.ticket_id, ticket_number: f.ticket_number, title: f.title, rule: hit.rule, why: hit.why, cause: f.cause,
      fix_text: f.fix_text, parts: f.parts, minutes: f.minutes, fixed_by: f.fixed_by, fixed_at: f.fixed_at, href: f.href });
  }
  found.sort((a, b) => RULES.indexOf(a.rule) - RULES.indexOf(b.rule) || b.fixed_at.localeCompare(a.fixed_at) || a.id.localeCompare(b.id));
  return found.slice(0, Math.max(0, Math.min(limit, MAX_PANEL)));
}

// ---- words on screen ------------------------------------------------------------------------------------------------

/** "45 min", "1 h 5 min", "2 h"; null when not written. */
export function minutesText(m: number | null | undefined): string | null {
  if (m === null || m === undefined || !Number.isFinite(m) || m < 0) return null;
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60), r = m % 60;
  return r ? `${h} h ${r} min` : `${h} h`;
}

export const partsText = (parts: string[]): string => (parts.length ? parts.join(", ") : "No parts");

/** "Replaced the fan · 22-FAN1 · 45 min" for the copy button and the screen reader. */
export function fixSummary(f: Pick<PastFix, "fix_text" | "cause" | "parts" | "minutes">): string {
  return [f.fix_text || f.cause, f.parts.length ? f.parts.join(", ") : null, minutesText(f.minutes)].filter(Boolean).join(" · ");
}

export function dayText(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}

export const LAST_FIX_LABEL: Record<LastFix, string> = { held: "Fix held", watching: "Watching", unfixed: "No fix yet" };
export const LAST_FIX_TONE: Record<LastFix, "success" | "info" | "danger"> = { held: "success", watching: "info", unfixed: "danger" };

export function lastFixNote(r: Pick<RepeatFault, "last_fix">): string {
  return r.last_fix === "held" ? `No new stop for ${REPEAT_DAYS} days after the last fix.`
    : r.last_fix === "watching" ? `The last fix is under ${REPEAT_DAYS} days old, so it is too soon to say it held.` : "The latest stop has no fix written yet.";
}

/** "4 and 9 days after the previous fix". */
export function backText(days: number[]): string {
  if (!days.length) return "";
  const parts = days.map((d) => (Number.isInteger(d) ? String(d) : d.toFixed(1)));
  const joined = parts.length > 1 ? `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}` : parts[0];
  return `${joined} ${days.length === 1 && days[0] === 1 ? "day" : "days"} after the previous fix`;
}

export const faultLabel = (r: Pick<RepeatFault, "fault_code" | "alarm_text">): string => r.fault_code || r.alarm_text || "Fault";

/** The skip count the plant sees: "Fix written on 7 of 9 closed tickets, 1 skipped". */
export function statsText(s: { closed: number; written: number; skipped: number }): string {
  if (!s.closed) return "No maintenance ticket was closed as fixed yet.";
  const skipped = s.skipped ? `, ${s.skipped} skipped` : "";
  return `Fix written on ${s.written} of ${s.closed} closed ${s.closed === 1 ? "ticket" : "tickets"}${skipped}`;
}

// ---- close with a fix -----------------------------------------------------------------------------------------------

export interface FixValues extends Record<string, string> { cause: string; fix_text: string; parts: string; minutes: string }

/** The cause or what fixed it must be written; parts and minutes are optional. */
export const FIX_SCHEMA: Schema<FixValues> = {
  cause: { label: "Cause", rules: [maxLen(300)] },
  fix_text: { label: "What fixed it", rules: [maxLen(1000)] },
  parts: { label: "Parts used", rules: [maxLen(600)] },
  minutes: { label: "Minutes to fix", rules: [(v) => (v.trim() === "" || (/^\d+$/.test(v.trim()) && Number(v) <= 100000) ? null : "Enter whole minutes, like 45.")] },
};

export const parsePartsText = (text: string): string[] => {
  const seen = new Set<string>();
  return text.split(/[,;\n]/).map((p) => p.replace(/\s+/g, " ").trim().slice(0, 80)).filter((p) => {
    const k = p.toLowerCase();
    if (!p || seen.has(k)) return false;
    seen.add(k);
    return true;
  }).slice(0, 12);
};

/** Null when it can be saved, else the sentence that says why not. */
export function fixProblem(v: FixValues): string | null {
  return v.cause.trim() || v.fix_text.trim() ? null : "Write the cause or what fixed it, or skip this.";
}

export function fixBody(v: FixValues, yourName: string) {
  const m = v.minutes.trim();
  return { your_name: yourName, cause: v.cause.trim(), fix_text: v.fix_text.trim(), parts: parsePartsText(v.parts), minutes: m === "" ? null : Number(m) };
}

export const toValues = (f: { cause: string; fix_text: string; parts: string[]; minutes: number | null }): FixValues =>
  ({ cause: f.cause, fix_text: f.fix_text, parts: f.parts.join(", "), minutes: f.minutes === null ? "" : String(f.minutes) });
