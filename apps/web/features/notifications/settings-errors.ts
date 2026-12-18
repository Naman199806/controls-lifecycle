/** Per-field errors for the notification settings forms, keyed by the field that shows them (so each shows beside its input). */
import { checkModes, validate, type Modes, type PrefsForm } from "./logic";

/** "How I hear about it": the phone field carries the format and "needed for text" errors; the inbox rule sits on its own key. */
export function modeErrors(m: Modes): Record<string, string> {
  const out: Record<string, string> = {};
  const msg = checkModes(m);
  if (!msg) return out;
  if (msg === "The in-app inbox is always on.") out.in_app = msg; else out.phone = msg;
  return out;
}
export const MODE_ORDER = ["in_app", "phone"];

/** "My notifications": one key per kind, plus `quiet` and `tz`. Same rules as `validate`. */
export function prefErrors(form: PrefsForm): Record<string, string> { return validate(form); }
export const prefOrder = (form: PrefsForm): string[] => [...form.items.map((i) => i.kind), "quiet", "tz"];

/** True when the form differs from what was last loaded or saved. */
export const sameJson = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
