/** Pure helpers for nameplate capture (no React), so they run under `node --test`. */
import { translator, type Translate } from "../../lib/i18n/index";
import type { NameplateProposal } from "../../lib/types";

const EN = translator("en");

export const MAX_IMAGE_BYTES = 10 * 1024 * 1024;
export const IMAGE_TYPES = ["image/jpeg", "image/png", "image/webp"];
/** Below this per-field confidence the field is flagged "Low confidence". */
export const LOW_CONFIDENCE = 0.6;

export type FieldKey = Exclude<keyof NameplateProposal, "confidence" | "notes" | "overall_confidence" | "unreadable_fields">;

/** The label of each field is the message `capture.field_<key>`. */
export const FIELDS: { key: FieldKey; mono?: boolean }[] = [
  { key: "manufacturer" },
  { key: "catalog_number", mono: true },
  { key: "catalog_number_normalized", mono: true },
  { key: "series", mono: true },
  { key: "product_type" },
  { key: "serial_number", mono: true },
  { key: "firmware", mono: true },
  { key: "voltage" },
  { key: "current" },
  { key: "frequency" },
  { key: "date_code", mono: true },
];

export type Draft = Record<FieldKey, string>;

export function imageProblem(file: { type: string; size: number }, t: Translate = EN): string | null {
  if (!IMAGE_TYPES.includes(file.type)) return t("capture.bad_type");
  if (file.size > MAX_IMAGE_BYTES) return t("capture.too_big");
  return null;
}

export function draftFrom(p: NameplateProposal): Draft {
  return Object.fromEntries(FIELDS.map(({ key }) => [key, (p[key] as string | null | undefined) ?? ""])) as Draft;
}

/** An empty review form, for typing the nameplate in by hand (AI off, or the photo cannot be read). */
export const TYPED: NameplateProposal = {
  ...Object.fromEntries(FIELDS.map(({ key }) => [key, null])),
  confidence: {}, unreadable_fields: [], notes: [], overall_confidence: null,
} as unknown as NameplateProposal;

export type FieldFlag = "low" | "unreadable" | "ok" | "none";

export function fieldFlag(p: NameplateProposal, key: FieldKey): FieldFlag {
  if (p.unreadable_fields.includes(key)) return "unreadable";
  const c = p.confidence[key];
  if (c == null) return "none";
  return c < LOW_CONFIDENCE ? "low" : "ok";
}

export const pct = (c: number | null | undefined): string | null => (c == null ? null : `${Math.round(c * 100)}%`);

/** A capture the user reviewed and saved against a machine (kept on this device only). */
export interface SavedCapture {
  id: string;
  machineId: string;
  machineName: string;
  savedAt: string;
  fields: Draft;
}

export const CAPTURES_KEY = "cl.captures.v1";
type Store = Pick<Storage, "getItem" | "setItem">;

export function loadCaptures(store: Store | null | undefined): SavedCapture[] {
  try {
    const raw = store?.getItem(CAPTURES_KEY);
    const list = raw ? (JSON.parse(raw) as unknown) : [];
    return Array.isArray(list) ? (list as SavedCapture[]).filter((c) => c && typeof c.id === "string" && c.fields) : [];
  } catch {
    return [];
  }
}

export function saveCaptures(store: Store | null | undefined, list: SavedCapture[]): void {
  try { store?.setItem(CAPTURES_KEY, JSON.stringify(list)); } catch { /* storage blocked */ }
}

/** Newest first. The catalog number shown is the normalized one when present. */
export function addCapture(list: SavedCapture[], c: Omit<SavedCapture, "id">): SavedCapture[] {
  const id = `cap-${list.length + 1}-${c.savedAt}`;
  return [{ ...c, id }, ...list];
}

export function displayCatalog(f: Partial<Draft>): string {
  return (f.catalog_number_normalized || f.catalog_number || "").trim();
}
