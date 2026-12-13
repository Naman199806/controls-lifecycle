"use client";
/** Local-only event store for sample mode (brief 192). With no events API configured the funnel lives in this browser's
 *  localStorage. Off means nothing is written. Integration note in the PR: the real thing posts to an events endpoint. */
import { API_CONFIGURED } from "@/lib/api";
import { shouldRecord, validScore } from "./logic";
import type { EaseAnswer, EaseTrigger, FunnelEvent, StepKey } from "./types";

const EVENTS = "cl.funnel.events";
const EASE = "cl.funnel.ease";
const OFF = (tenant: string) => `cl.funnel.off.${tenant}`;
const ASKED = (tenant: string, t: EaseTrigger) => `cl.funnel.asked.${tenant}.${t}`;
const MAX_EVENTS = 5000;

function read<T>(key: string): T[] {
  try { const raw = window.localStorage.getItem(key); return raw ? (JSON.parse(raw) as T[]) : []; } catch { return []; }
}
function write(key: string, v: unknown) { try { window.localStorage.setItem(key, JSON.stringify(v)); } catch { /* storage blocked: nothing recorded */ } }

export function isRecordingOn(tenant: string): boolean {
  try { return window.localStorage.getItem(OFF(tenant)) !== "1"; } catch { return false; }
}
export function setRecording(tenant: string, on: boolean): void {
  try { if (on) window.localStorage.removeItem(OFF(tenant)); else window.localStorage.setItem(OFF(tenant), "1"); } catch { /* ignore */ }
}

export const localEvents = (): FunnelEvent[] => read<FunnelEvent>(EVENTS);
export const localEase = (): EaseAnswer[] => read<EaseAnswer>(EASE);

export function clearRecorded(): void {
  try { window.localStorage.removeItem(EVENTS); window.localStorage.removeItem(EASE); } catch { /* ignore */ }
}

/** Records one product event unless the company switched recording off. Returns whether it was written. */
export function track(e: FunnelEvent): boolean {
  if (API_CONFIGURED) return false; // server-side events: see PR integration notes
  const existing = localEvents();
  if (!shouldRecord(isRecordingOn(e.tenant), existing, e)) return false;
  write(EVENTS, [...existing, e].slice(-MAX_EVENTS));
  window.dispatchEvent(new CustomEvent("cl:funnel-recorded", { detail: e }));
  return true;
}

/** Fire from any page: `announce("first_upload")`. The host (see funnel-host.tsx) fills in tenant, role and line. */
export function announce(step: StepKey): void {
  if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent("cl:funnel", { detail: { step } }));
}

export function shouldAsk(tenant: string, trigger: EaseTrigger): boolean {
  if (!isRecordingOn(tenant)) return false;
  try { return window.localStorage.getItem(ASKED(tenant, trigger)) !== "1"; } catch { return false; }
}
export function markAsked(tenant: string, trigger: EaseTrigger): void {
  try { window.localStorage.setItem(ASKED(tenant, trigger), "1"); } catch { /* ignore */ }
}

export function saveEase(a: EaseAnswer): boolean {
  if (!validScore(a.score) || !isRecordingOn(a.tenant)) return false;
  write(EASE, [...localEase(), { ...a, comment: a.comment.trim().slice(0, 500) }]);
  return true;
}
