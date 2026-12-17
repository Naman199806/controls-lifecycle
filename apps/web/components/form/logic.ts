/** Form logic with no React: when errors show, the submit summary, local drafts and the unsaved check (brief 252). */

export type Rule<V> = (value: string, values: V) => string | null;
export type Schema<V extends Record<string, string>> = { [K in keyof V]?: { label: string; required?: boolean; rules?: Rule<V>[] } };

export const required = (label: string): Rule<Record<string, string>> => (v) => (v.trim() ? null : `${label} is required.`);
export const maxLen = (n: number): Rule<Record<string, string>> => (v) => (v.length > n ? `Use at most ${n} characters.` : null);
export const isNumber: Rule<Record<string, string>> = (v) => (v.trim() === "" || Number.isFinite(Number(v)) ? null : "Enter a number.");

/** Every error in the schema, keyed by field. Required comes first so the message is the most useful one. */
export function validate<V extends Record<string, string>>(schema: Schema<V>, values: V): Partial<Record<keyof V, string>> {
  const out: Partial<Record<keyof V, string>> = {};
  for (const key of Object.keys(schema) as (keyof V)[]) {
    const spec = schema[key]!;
    const value = values[key] ?? "";
    if (spec.required && !value.trim()) { out[key] = `${spec.label} is required.`; continue; }
    for (const rule of spec.rules ?? []) {
      const msg = rule(value, values);
      if (msg) { out[key] = msg; break; }
    }
  }
  return out;
}

/** An error shows after the person leaves the field (blur) or after a submit attempt, never while typing. */
export function visibleError(errors: Record<string, string | undefined>, touched: Record<string, boolean>, submitted: boolean, key: string): string | null {
  return (touched[key] || submitted) && errors[key] ? errors[key]! : null;
}

export interface SummaryItem { key: string; message: string; href: string }
export const fieldId = (formId: string, key: string) => `${formId}-${key}`;
/** The error summary on submit: one link per failing field, in schema order, pointing at the field's id. */
export function errorSummary(formId: string, errors: Record<string, string | undefined>, order: string[]): SummaryItem[] {
  return order.filter((k) => errors[k]).map((key) => ({ key, message: errors[key]!, href: `#${fieldId(formId, key)}` }));
}

/** Required fields are marked in words so a screen reader and a quick glance both get it. */
export const requiredLabel = (label: string, isRequired: boolean | undefined) => (isRequired ? `${label} (required)` : `${label} (optional)`);

/* ---- drafts ---- */
export interface Draft { value: string; savedAt: number }
export interface StoreLike { getItem(k: string): string | null; setItem(k: string, v: string): void; removeItem(k: string): void }
export const draftKey = (id: string) => `racklore:draft:${id}`;

export function saveDraft(store: StoreLike, id: string, value: string, now = Date.now()) {
  if (!value.trim()) { store.removeItem(draftKey(id)); return; }
  store.setItem(draftKey(id), JSON.stringify({ value, savedAt: now } satisfies Draft));
}
export function loadDraft(store: StoreLike, id: string, current = ""): Draft | null {
  try {
    const raw = store.getItem(draftKey(id));
    if (!raw) return null;
    const d = JSON.parse(raw) as Draft;
    if (typeof d.value !== "string" || typeof d.savedAt !== "number") return null;
    return d.value === current ? null : d;
  } catch { return null; }
}
export const clearDraft = (store: StoreLike, id: string) => store.removeItem(draftKey(id));
export function restoreText(d: Draft, locale?: string): string {
  const t = new Date(d.savedAt).toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit", hour12: false });
  return `Restore your draft from ${t}?`;
}

/* ---- unsaved ---- */
export function isDirty(initial: Record<string, string>, current: Record<string, string>): boolean {
  const keys = new Set([...Object.keys(initial), ...Object.keys(current)]);
  for (const k of keys) if ((initial[k] ?? "") !== (current[k] ?? "")) return true;
  return false;
}
export const LEAVE_MESSAGE = "You have unsaved changes. Leave without saving?";
