/** Per-field errors for the line settings form (same rules as `validateSettings`, one message per field so each shows next to its input). */
import { KIND_LABEL, KINDS as ALL_KINDS } from "./quality-logic";
import type { LineSettingsBody } from "./quality-types";

/** The kinds with a threshold box on the page (a spare below its minimum has none). */
const KINDS = ALL_KINDS.filter((k) => k !== "critical_spare_below_min");
const HHMM = /^([01]\d|2[0-3]):[0-5]\d$/;
const range = (v: number, lo: number, hi: number) => Number.isFinite(v) && v >= lo && v <= hi;

/** Keys: `dedupe`, `chatter`, `escalate`, `threshold-<kind>`, `window-<i>`. The order is the order of the page. */
export function settingsErrors(s: LineSettingsBody): Record<string, string> {
  const out: Record<string, string> = {};
  for (const k of KINDS) {
    const v = s.thresholds[k];
    if (v != null && !range(v, 0, 100000)) out[`threshold-${k}`] = `${KIND_LABEL[k] ?? k}: use a number from 0 to 100000, or leave it blank.`;
  }
  s.quiet_windows.forEach((w, i) => {
    if (!w.shift.trim()) out[`window-${i}`] = "Name this quiet window by its shift.";
    else if (!HHMM.test(w.start) || !HHMM.test(w.end)) out[`window-${i}`] = `${w.shift}: give both times as HH:MM, 24 hour.`;
  });
  if (!range(s.dedupe_window_minutes, 1, 1440)) out.dedupe = "Group repeats within 1 to 1440 minutes.";
  if (!range(s.chatter_limit_per_hour, 1, 600)) out.chatter = "Chattering limit is 1 to 600 fires an hour.";
  if (!range(s.manager_escalate_minutes, 1, 10080)) out.escalate = "Tell the manager after 1 minute to 7 days (10080 minutes).";
  return out;
}

export const settingsOrder = (s: LineSettingsBody): string[] => [
  ...KINDS.map((k) => `threshold-${k}`), ...s.quiet_windows.map((_, i) => `window-${i}`), "dedupe", "chatter", "escalate",
];
