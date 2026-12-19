/** Go-live checklist client (brief 207). Read-only. Offline (no API configured) it runs on the sample in ./checklist-mock. */
import { API_CONFIGURED, api } from "@/lib/api";
import { listPlants } from "@/features/plants/api";
import { SAMPLE_PLANT, factsAtStep, sampleRehearsal, samplePilotHealth } from "./checklist-mock";
import { getChecklist as getPilotReady } from "@/features/pilot-ready/api";
import type { LineSignals } from "./afternoon";
import type { GoLiveFacts, PilotHealth, RehearsalReport } from "./checklist-types";

const STEP_KEY = "racklore.golive.sample-step";
const REHEARSED_KEY = "racklore.golive.sample-rehearsed";

export function getSampleStep(): number {
  if (typeof window === "undefined") return 0;
  const n = Number(window.sessionStorage.getItem(STEP_KEY) ?? "0");
  return Number.isInteger(n) && n >= 0 && n <= 10 ? n : 0;
}
export function setSampleStep(n: number): void {
  if (typeof window !== "undefined") window.sessionStorage.setItem(STEP_KEY, String(n));
}

export interface PlantChoice { id: string; name: string }

export async function listChoices(): Promise<PlantChoice[]> {
  if (!API_CONFIGURED) return [{ id: SAMPLE_PLANT.id, name: SAMPLE_PLANT.name }];
  return (await listPlants()).map((p) => ({ id: p.id, name: p.name }));
}

export async function getFacts(plantId: string): Promise<GoLiveFacts> {
  if (!API_CONFIGURED) { await new Promise((r) => setTimeout(r, 120)); return factsAtStep(getSampleStep()); }
  return api.get<GoLiveFacts>(`/go-live/plants/${encodeURIComponent(plantId)}/facts`);
}

/** The latest simulated readiness report for the plant, or null when none was run. */
export async function getRehearsal(plantId: string): Promise<RehearsalReport | null> {
  if (!API_CONFIGURED) return typeof window !== "undefined" && window.sessionStorage.getItem(REHEARSED_KEY) === "1" ? sampleRehearsal(plantId) : null;
  const r = await api.get<{ report: RehearsalReport | null }>(`/go-live/plants/${encodeURIComponent(plantId)}/rehearsal`);
  return r.report;
}

export async function getPilotHealth(): Promise<PilotHealth> {
  if (!API_CONFIGURED) { await new Promise((r) => setTimeout(r, 120)); return samplePilotHealth(); }
  return api.get<PilotHealth>("/admin/pilot-health");
}

/** Sample mode only: "run" the rehearsal. With an API the report comes from `python -m plantsim rehearse`, uploaded by the engineer. */
export function runSampleRehearsal(): void {
  if (typeof window !== "undefined") window.sessionStorage.setItem(REHEARSED_KEY, "1");
}
export function resetSample(): void {
  if (typeof window === "undefined") return;
  window.sessionStorage.removeItem(STEP_KEY);
  window.sessionStorage.removeItem(REHEARSED_KEY);
}

/** The line's first stop and baseline lock, from its pilot-ready record (brief 277). Null when the plant has no line yet. */
export async function getLineSignals(lineId: string | null): Promise<LineSignals | null> {
  if (!lineId) return null;
  const r = await getPilotReady(lineId);
  const base = r.items.find((i) => i.key === "baseline");
  return { first_stop: r.first_data, baseline_locked_on: base?.passed ? /\d{4}-\d{2}-\d{2}/.exec(base.number)?.[0] ?? "locked" : null };
}
