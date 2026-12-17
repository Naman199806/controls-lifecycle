/** Pilot ready client (brief 243). Read-only apart from locking our own baseline. Offline (no API configured) it runs on ./mock. */
import { API_CONFIGURED, api } from "@/lib/api";
import { SAMPLE_PROOF, SAMPLE_TEMPLATES, sampleDashboard, sampleReady } from "./mock";
import type { Dashboard, ImportTemplate, PilotReady, Proof } from "./types";

const enc = encodeURIComponent;
const pause = () => new Promise((r) => setTimeout(r, 120));
const locked = new Set<string>();   // sample mode only

export async function listTemplates(): Promise<ImportTemplate[]> {
  if (!API_CONFIGURED) return SAMPLE_TEMPLATES;
  return (await api.get<{ templates: ImportTemplate[] }>("/pilot-ready/templates")).templates;
}

export async function getDashboard(): Promise<Dashboard> {
  if (!API_CONFIGURED) { await pause(); return sampleDashboard(); }
  return api.get<Dashboard>("/pilot-ready/dashboard?limit=50");
}

export async function getChecklist(lineId: string): Promise<PilotReady> {
  if (!API_CONFIGURED) { await pause(); return sampleReady(lineId, locked.has(lineId)); }
  return api.get<PilotReady>(`/lines/${enc(lineId)}/pilot-ready`);
}

export async function lockBaseline(lineId: string): Promise<PilotReady> {
  if (!API_CONFIGURED) { locked.add(lineId); return getChecklist(lineId); }
  return api.post<PilotReady>(`/lines/${enc(lineId)}/pilot-ready/baseline-lock`, {});
}

export async function getProof(): Promise<Proof> {
  if (!API_CONFIGURED) { await pause(); return SAMPLE_PROOF; }
  return api.get<Proof>("/pilot-ready/read-only-proof");
}
