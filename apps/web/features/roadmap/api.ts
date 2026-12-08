/** Capex roadmap services. Every number (cost, risk, the plan) comes from rules.roadmap on the API; the web shows it.
 *  Offline (no API configured) they serve the generated demo roadmaps (./demo-data) for the demo plant, keep
 *  decisions in memory for the session, and refuse to re-plan (the planner runs on the API, not in the browser). */
import { api, API_CONFIGURED, createClient } from "@/lib/api";
import { filenameFrom } from "@/features/reports/report-url";
import { DEMO_COMPARE, DEMO_LINE_ROADMAPS, DEMO_PLANT_ROADMAP } from "./demo-data";
import { plantExportPath, scenarioExportPath } from "./logic";
import type {
  CompareResult, Decision, EstimateIn, LineRoadmap, PlantRoadmap, Scenario, ScenarioIn, SummaryResult,
} from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

export { API_CONFIGURED as ROADMAP_USES_API };
export const OFFLINE_PLAN = "Sample data: planning needs the API (rules.roadmap runs there, not in the browser).";
export const OFFLINE_EXPORT = "Sample data: the PDF and Excel files are made by the API.";

let mock: Record<string, LineRoadmap> | null = null;
function demo(): Record<string, LineRoadmap> {
  if (!mock) mock = structuredClone(DEMO_LINE_ROADMAPS);
  return mock;
}
function emptyLine(lineId: string): LineRoadmap {
  const base = DEMO_LINE_ROADMAPS["line-a1"];
  return { ...base, line_id: lineId, line_name: "", roadmap_id: null, estimates: [], scenarios: [],
    packages: { ...base.packages, packages: [], other_risk: 0, risk_now: 0 } };
}
function findScenario(id: string): [LineRoadmap, Scenario] {
  for (const line of Object.values(demo())) {
    const s = line.scenarios.find((x) => x.id === id);
    if (s) return [line, s];
  }
  throw new Error("Scenario not found");
}

export async function getLineRoadmap(lineId: string): Promise<LineRoadmap> {
  if (!API_CONFIGURED) { await pause(200); return structuredClone(demo()[lineId] ?? emptyLine(lineId)); }
  return api.get<LineRoadmap>(`/lines/${enc(lineId)}/roadmap`);
}

export async function setEstimate(lineId: string, key: string, body: EstimateIn | null): Promise<LineRoadmap> {
  if (!API_CONFIGURED) { await pause(200); throw new Error(OFFLINE_PLAN); }
  const path = `/lines/${enc(lineId)}/roadmap/packages/${enc(key)}/estimate`;
  return body ? api.put<LineRoadmap>(path, { body }) : api.delete<LineRoadmap>(path);
}

export async function createScenario(lineId: string, body: ScenarioIn): Promise<Scenario> {
  if (!API_CONFIGURED) { await pause(200); throw new Error(OFFLINE_PLAN); }
  return api.post<Scenario>(`/lines/${enc(lineId)}/roadmap/scenarios`, { body });
}

export async function updateScenario(id: string, body: ScenarioIn): Promise<Scenario> {
  if (!API_CONFIGURED) { await pause(200); throw new Error(OFFLINE_PLAN); }
  return api.put<Scenario>(`/roadmap-scenarios/${enc(id)}`, { body });
}

export async function deleteScenario(id: string): Promise<void> {
  if (!API_CONFIGURED) { await pause(150); throw new Error(OFFLINE_PLAN); }
  await api.delete(`/roadmap-scenarios/${enc(id)}`);
}

export async function decideScenario(id: string, decision: Decision, note?: string): Promise<Scenario> {
  if (!API_CONFIGURED) {
    await pause(200);
    const [line, s] = findScenario(id);
    const status = decision === "withdrawn" ? "draft" : decision;
    const next: Scenario = { ...s, status, approvals: [...(s.approvals ?? []),
      { decision, note: note || null, decided_by: null, decided_at: new Date().toISOString() }] };
    line.scenarios = line.scenarios.map((x) => (x.id === id ? next : x));
    return structuredClone(next);
  }
  return api.post<Scenario>(`/roadmap-scenarios/${enc(id)}/decision`, { body: { decision, note: note || null } });
}

export async function summarizeScenario(id: string): Promise<SummaryResult> {
  if (!API_CONFIGURED) {
    await pause(400);
    const [, s] = findScenario(id);
    return { ai_status: "not_configured", message: "Sample data: the summary is written on the API.", facts: s.summary_cites,
      scenario: structuredClone(s) };
  }
  return api.post<SummaryResult>(`/roadmap-scenarios/${enc(id)}/summary`, { timeoutMs: 60_000 });
}

export async function compareScenarios(lineId: string, ids: string[]): Promise<CompareResult> {
  if (!API_CONFIGURED) {
    await pause(150);
    const line = demo()[lineId];
    const picked = (line?.scenarios ?? []).filter((s) => ids.includes(s.id));
    const rows = DEMO_COMPARE.rows.filter((r) => picked.some((s) => s.name === r.name));
    return { rows, scenarios: structuredClone(picked) };
  }
  return api.get<CompareResult>(`/lines/${enc(lineId)}/roadmap/compare`, { query: { ids: ids.join(",") } });
}

export async function getPlantRoadmap(plantId: string): Promise<PlantRoadmap> {
  if (!API_CONFIGURED) {
    await pause(200);
    if (plantId === DEMO_PLANT_ROADMAP.plant_id) {
      const out = structuredClone(DEMO_PLANT_ROADMAP);
      for (const l of out.lines) {      // decisions made offline this session show in the roll-up too
        const s = demo()[l.line_id]?.scenarios.find((x) => x.id === l.scenario_id);
        if (s) l.status = s.status;
      }
      return out;
    }
    return { ...structuredClone(DEMO_PLANT_ROADMAP), plant_id: plantId, plant_name: "", lines: [],
      rollup: { lines: [], years: [], risk_now: 0, risk_end: 0, total_spend: { low: 0, high: 0 }, top_packages: [],
        calculator_version: DEMO_PLANT_ROADMAP.calculator_version } };
  }
  return api.get<PlantRoadmap>(`/plants/${enc(plantId)}/roadmap`);
}

/** Downloads a PDF or workbook through the shared client (auth, tenant and request-id headers) and saves it. */
export async function downloadExport(path: string, fallbackName: string): Promise<string> {
  if (!API_CONFIGURED) { await pause(100); throw new Error(OFFLINE_EXPORT); }
  let blob: Blob | null = null;
  let disposition: string | null = null;
  const client = createClient({
    fetch: async (input, init) => {
      const res = await fetch(input, init);
      if (!res.ok) return res;
      blob = await res.blob();
      disposition = res.headers.get("Content-Disposition");
      return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
    },
    timeoutMs: 120_000,
  });
  await client.get(path);
  const name = filenameFrom(disposition, fallbackName);
  if (blob) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  }
  return name;
}

export const downloadScenario = (id: string, format: "pdf" | "xlsx") =>
  downloadExport(scenarioExportPath(id, format), `roadmap.${format}`);
export const downloadPlant = (id: string, format: "pdf" | "xlsx") =>
  downloadExport(plantExportPath(id, format), `plant-roadmap.${format}`);
