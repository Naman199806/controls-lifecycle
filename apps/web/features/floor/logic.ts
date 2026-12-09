/** Pure helpers of the floor app (brief 110): scanned text -> token, a log from what the person entered, the
 *  50-machine card cache, and short time labels. No browser APIs, so they are unit-tested in node. */
import type { Translate } from "@/lib/i18n";
import type { FloorLogIn, PartUsed } from "./types";

export const TOKEN_RE = /^[A-Za-z0-9_-]{22,64}$/;
export const CACHE_MAX = 50;
const MAX_MINUTES = 1440;

/** The token from a scanned QR (a `/floor/t/<token>` URL) or a typed label code; null for anything else. */
export function tokenFromScan(text: string): string | null {
  const t = (text ?? "").trim();
  if (!t) return null;
  if (TOKEN_RE.test(t)) return t;
  try {
    const u = new URL(t);
    const m = u.pathname.match(/\/floor\/t\/([A-Za-z0-9_-]{22,64})\/?$/);
    return m ? m[1] : null;
  } catch {
    return null;
  }
}

export function newId(): string {
  const c = globalThis.crypto as Crypto | undefined;
  if (c?.randomUUID) return c.randomUUID();
  const h = Array.from({ length: 32 }, () => Math.floor(Math.random() * 16).toString(16));
  h[12] = "4";
  h[16] = ((parseInt(h[16], 16) & 0x3) | 0x8).toString(16);
  const s = h.join("");
  return `${s.slice(0, 8)}-${s.slice(8, 12)}-${s.slice(12, 16)}-${s.slice(16, 20)}-${s.slice(20)}`;
}

export function minutesBetween(startIso: string, end: Date): number {
  const ms = end.getTime() - new Date(startIso).getTime();
  if (!Number.isFinite(ms) || ms <= 0) return 0;
  return Math.min(MAX_MINUTES, Math.round(ms / 60_000));
}

export interface LogDraft {
  machineId: string;
  tagId?: string | null;
  note?: string;
  voiceText?: string;
  photoId?: string | null;
  caption?: string;
  parts?: PartUsed[];
  minutes?: number | null;
  startedAt?: string | null;   // "start work" time: minutes are counted to now
}

const clean = (v?: string | null) => {
  const t = (v ?? "").trim();
  return t ? t : null;
};

/** Thrown by makeLog when there is nothing to log; screens show their own translation of it. */
export class EmptyLogError extends Error {
  constructor() {
    super("Add a note, a voice note, a photo, parts used or time on the job.");
  }
}

/** One log entry, made on the phone (its client_id is the idempotency key). Throws when there is nothing to log. */
export function makeLog(d: LogDraft, now: Date = new Date(), clientId: string = newId()): FloorLogIn {
  const parts = (d.parts ?? [])
    .map((p) => ({ catalog_number: p.catalog_number.trim(), quantity: Math.max(1, Math.min(1000, Math.round(p.quantity))) }))
    .filter((p) => p.catalog_number);
  let minutes = d.minutes ?? null;
  if (minutes == null && d.startedAt) minutes = minutesBetween(d.startedAt, now);
  const log: FloorLogIn = {
    client_id: clientId,
    machine_id: d.machineId,
    logged_at: now.toISOString(),
    note: clean(d.note),
    voice_text: clean(d.voiceText),
    photo_caption: d.photoId ? clean(d.caption) : null,
    parts_used: parts,
    minutes,
    started_at: d.startedAt ?? null,
    tag_id: d.tagId ?? null,
  };
  if (!log.note && !log.voice_text && !d.photoId && log.minutes == null && !parts.length) {
    throw new EmptyLogError();
  }
  return log;
}

export interface CacheEntry { machineId: string; openedAt: number }

/** Keep the CACHE_MAX machines opened most recently (newest first); the rest are dropped from the phone. */
export function pruneCache(entries: CacheEntry[], max: number = CACHE_MAX): { keep: CacheEntry[]; drop: string[] } {
  const sorted = [...entries].sort((a, b) => b.openedAt - a.openedAt);
  return { keep: sorted.slice(0, max), drop: sorted.slice(max).map((e) => e.machineId) };
}

/** "5 min ago". English unless a translator is given (brief 131: keys age.*). */
export function cacheAgeLabel(iso: string, now: Date = new Date(), t?: Translate): string {
  const s = Math.max(0, (now.getTime() - new Date(iso).getTime()) / 1000);
  if (!t) {
    if (s < 60) return "just now";
    if (s < 3600) return `${Math.round(s / 60)} min ago`;
    if (s < 86400) return `${Math.round(s / 3600)} h ago`;
    const d = Math.round(s / 86400);
    return `${d} day${d === 1 ? "" : "s"} ago`;
  }
  if (s < 60) return t("age.now");
  if (s < 3600) return t("age.min", { n: Math.round(s / 60) });
  if (s < 86400) return t("age.hour", { n: Math.round(s / 3600) });
  return t("age.day", { n: Math.round(s / 86400) });
}

export function durationLabel(minutes: number): string {
  if (minutes < 60) return `${minutes} min`;
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m ? `${h} h ${m} min` : `${h} h`;
}
