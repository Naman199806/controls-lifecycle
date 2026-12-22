"use client";
/** Small shared state for two-tap capture (brief 256): is the sheet open, the toasts, and the offline queue on this device. */
import { useSyncExternalStore } from "react";
import type { CaptureKind } from "./quick";
import { parseQueue, QUEUE_KEY, type QueuedCapture } from "./quick-queue";

const listeners = new Set<() => void>();
const emit = () => listeners.forEach((f) => f());
const subscribe = (cb: () => void) => { listeners.add(cb); return () => { listeners.delete(cb); }; };

/* ---------- sheet ---------- */
let sheet: { open: boolean; kind: CaptureKind | null } = { open: false, kind: null };
export const openCapture = (kind: CaptureKind | null = null) => { sheet = { open: true, kind }; emit(); };
export const closeCapture = () => { sheet = { open: false, kind: null }; emit(); };
const serverSheet = { open: false, kind: null as CaptureKind | null };
export const useSheet = () => useSyncExternalStore(subscribe, () => sheet, () => serverSheet);

/* ---------- toasts ---------- */
export interface CaptureToast { id: string; message: string; ticketId: string | null; ticketNumber: string | null; queuedId: string | null }
let toasts: CaptureToast[] = [];
export const pushToast = (t: Omit<CaptureToast, "id">) => { const id = `${Date.now()}-${Math.random().toString(16).slice(2)}`; toasts = [...toasts, { ...t, id }]; emit(); return id; };
export const dropToast = (id: string) => { toasts = toasts.filter((t) => t.id !== id); emit(); };
export const useToasts = () => useSyncExternalStore(subscribe, () => toasts, () => []);

/* ---------- offline queue (localStorage, this device) ---------- */
const memory: { raw: string | null } = { raw: null };
function readRaw(): string {
  if (memory.raw !== null) return memory.raw;
  try { return window.localStorage.getItem(QUEUE_KEY) ?? "[]"; } catch { return "[]"; }
}
function writeRaw(raw: string) {
  try { window.localStorage.setItem(QUEUE_KEY, raw); memory.raw = null; } catch { memory.raw = raw; /* full or blocked: lives until reload */ }
  emit();
}
export const readQueue = (): QueuedCapture[] => parseQueue(readRaw());
export const enqueue = (item: QueuedCapture) => writeRaw(JSON.stringify([...readQueue(), item]));
export const dequeue = (id: string) => writeRaw(JSON.stringify(readQueue().filter((q) => q.id !== id)));
/** Stable string snapshot so useSyncExternalStore does not loop; parsed by the hook. */
export function useQueue(): QueuedCapture[] {
  const raw = useSyncExternalStore(subscribe, readRaw, () => "[]");
  return parseQueue(raw);
}
