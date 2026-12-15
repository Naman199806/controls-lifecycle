/** Evidence studies (brief 215). Studies live in this browser (localStorage) until the evidence endpoints exist; the
 *  sources are the synthetic sample offline. With the API configured there is no shift-level evidence endpoint yet, so
 *  no source is offered (nothing is made up). Read-only toward plant systems. */
import { API_CONFIGURED } from "@/lib/api";
import { approve, buildResult, makeStudy, selectWindows, sendBlockers } from "./logic";
import { sampleSources } from "./sample";
import type { EvidenceSource, EvidenceStudy } from "./types";

export const EVIDENCE_USES_SAMPLE = !API_CONFIGURED;
const KEY = "racklore.case-studies.evidence.v1";

function read(): EvidenceStudy[] {
  if (typeof window === "undefined") return [];
  try { const v = JSON.parse(window.localStorage.getItem(KEY) ?? "[]"); return Array.isArray(v) ? v : []; } catch { return []; }
}
const write = (xs: EvidenceStudy[]) => window.localStorage.setItem(KEY, JSON.stringify(xs));
const put = (s: EvidenceStudy) => { const xs = read(); write(xs.some((x) => x.id === s.id) ? xs.map((x) => (x.id === s.id ? s : x)) : [s, ...xs]); return s; };
const must = (id: string) => { const s = read().find((x) => x.id === id); if (!s) throw new Error("This case study was not found."); return s; };

export async function getEvidenceSources(): Promise<EvidenceSource[]> { return API_CONFIGURED ? [] : sampleSources(); }
export async function listEvidenceStudies(): Promise<EvidenceStudy[]> { return read(); }
export async function getEvidenceStudy(id: string): Promise<EvidenceStudy> { return must(id); }

export async function createEvidenceStudy(src: EvidenceSource): Promise<EvidenceStudy> {
  const sel = selectWindows(src);
  if (!sel.ok) throw new Error(sel.refusals.join(" "));
  return put(makeStudy(src, buildResult(src, sel), { id: `cs-${Date.now().toString(36)}-${read().length + 1}`, now: new Date().toISOString(), approverName: "" }));
}

/** Edits are for drafts only: the plant approves the exact text, so nothing changes after it is sent. */
export async function saveEvidenceStudy(s: EvidenceStudy): Promise<EvidenceStudy> {
  if (must(s.id).status !== "draft") throw new Error("Only a draft can be edited. Choose \"Edit again\" first; the plant will have to approve it again.");
  return put({ ...s, status: "draft", approval: null });
}

export async function sendEvidenceStudy(s: EvidenceStudy): Promise<EvidenceStudy> {
  const draft = await saveEvidenceStudy(s);
  const why = sendBlockers(draft);
  if (why.length) throw new Error(why[0]);
  return put({ ...draft, status: "awaiting_approval" });
}

export async function reopenEvidenceStudy(id: string): Promise<EvidenceStudy> { return put({ ...must(id), status: "draft", approval: null }); }
export async function approveEvidenceStudy(id: string, f: { name: string; role: string; plantName: boolean; logo: boolean }): Promise<EvidenceStudy> {
  return put(approve(must(id), f, new Date().toISOString()));
}
export async function deleteEvidenceStudy(id: string): Promise<void> { write(read().filter((x) => x.id !== id)); }
