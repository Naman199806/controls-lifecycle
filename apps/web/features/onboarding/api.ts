/**
 * Services for the guided pilot flow. Uses existing endpoints only:
 * - the plant risk report (features/reports),
 * - the plant hierarchy (features/plants),
 * - `POST /machines/{id}/risk/refresh` to re-check lifecycle data for machines with Unknown parts.
 * Without the API (mock mode) the research request is simulated and nothing leaves the browser.
 */
import { api, API_CONFIGURED } from "@/lib/api";
import { listLines, listMachines, listPlants } from "@/features/plants/api";
import { getReport } from "@/features/reports/api";
import type { Machine, Plant } from "@/lib/types";
import type { RiskReport } from "@/features/reports/types";
import { machinesToResearch } from "./logic";

export interface FirstReport {
  plant: Plant;
  report: RiskReport;
  machines: Machine[];
}

export async function plantMachines(plantId: string): Promise<Machine[]> {
  const out: Machine[] = [];
  for (const line of await listLines(plantId)) out.push(...(await listMachines(line.id)));
  return out;
}

/** The plant the report step shows: the one made in step 2, else the first plant of the company. */
export async function loadFirstReport(plantId: string | null): Promise<FirstReport | null> {
  const plants = await listPlants();
  const plant = plants.find((p) => p.id === plantId) ?? (plantId ? null : plants[0] ?? null);
  if (!plant) return null;
  const [report, machines] = await Promise.all([getReport("plant", plant.id), plantMachines(plant.id)]);
  return { plant, report, machines };
}

/** Asks for a lifecycle re-check of each machine that has Unknown parts. Read-only toward plants. */
export async function requestResearch(first: FirstReport): Promise<{ requested: number; failed: number }> {
  const ids = machinesToResearch(first.report, first.machines);
  if (!API_CONFIGURED) return { requested: ids.length, failed: 0 };
  const results = await Promise.allSettled(ids.map((id) => api.post(`/machines/${encodeURIComponent(id)}/risk/refresh`, { body: {} })));
  const failed = results.filter((r) => r.status === "rejected").length;
  if (failed === ids.length && ids.length > 0) throw (results[0] as PromiseRejectedResult).reason;
  return { requested: ids.length - failed, failed };
}
