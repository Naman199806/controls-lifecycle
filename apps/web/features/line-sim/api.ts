/** Line simulation services. Every number comes from rules.line_sim on the API; the web only shows it.
 *  Offline (no API configured) they serve the generated demo model and runs (./demo-data) for the demo line,
 *  keep model edits in memory for the session, and refuse to simulate (the engine runs on the API). */
import { api, API_CONFIGURED } from "@/lib/api";
import { DEMO_LINE_ID } from "@/features/kpis/demo-data";
import { DEMO_SIM_MODEL, DEMO_SIM_RUNS } from "./demo-data";
import type { LineModel, LineModelOut, SimRun, SimRunPage, SimulateRequest } from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

export const OFFLINE_SIMULATE =
  "Sample data: simulating needs the API (the engine runs there, seeded and versioned, not in the browser).";

let mockModel: LineModelOut | null = null;
function demoModel(): LineModelOut {
  if (!mockModel) mockModel = structuredClone(DEMO_SIM_MODEL);
  return mockModel;
}
function noModel(lineId: string): never {
  throw new Error(`No simulation data for line ${lineId} in sample mode`);
}

export async function getLineModel(lineId: string, days = 30): Promise<LineModelOut> {
  if (!API_CONFIGURED) {
    await pause(200);
    return lineId === DEMO_LINE_ID ? demoModel() : noModel(lineId);
  }
  return api.get<LineModelOut>(`/lines/${enc(lineId)}/sim-model`, { query: { days } });
}

export async function buildLineModel(lineId: string, days: number, expectedVersion: number | null): Promise<LineModelOut> {
  if (!API_CONFIGURED) { await pause(300); return lineId === DEMO_LINE_ID ? demoModel() : noModel(lineId); }
  return api.post<LineModelOut>(`/lines/${enc(lineId)}/sim-model/build`,
    { body: { days, expected_version: expectedVersion } });
}

export async function saveLineModel(lineId: string, model: LineModel, expectedVersion: number | null): Promise<LineModelOut> {
  if (!API_CONFIGURED) {
    await pause(200);
    const cur = demoModel();
    mockModel = { ...cur, model, version: (cur.version ?? 0) + 1, calibration: null, calibration_status: null,
      model_version: `${cur.model_version}*`, updated_at: new Date().toISOString() };
    return mockModel;
  }
  return api.put<LineModelOut>(`/lines/${enc(lineId)}/sim-model`, { body: { model, expected_version: expectedVersion } });
}

export async function calibrateLineModel(lineId: string, replications = 10, seed = 1):
  Promise<{ model: LineModelOut; run_id: string }> {
  if (!API_CONFIGURED) { await pause(200); throw new Error(OFFLINE_SIMULATE); }
  return api.post(`/lines/${enc(lineId)}/sim-model/calibrate`, { body: { replications, seed }, timeoutMs: 120_000 });
}

export async function simulate(lineId: string, req: SimulateRequest): Promise<SimRun> {
  if (!API_CONFIGURED) {
    await pause(300);
    const hit = req.proposal_id && !req.changes.length
      ? DEMO_SIM_RUNS.find((r) => r.proposal_id === req.proposal_id) : null;
    if (hit) return hit;
    throw new Error(OFFLINE_SIMULATE);
  }
  return api.post<SimRun>(`/lines/${enc(lineId)}/simulate`, { body: req, timeoutMs: 120_000 });
}

export async function listRuns(lineId: string): Promise<SimRunPage> {
  if (!API_CONFIGURED) {
    await pause(150);
    return { items: lineId === DEMO_LINE_ID ? DEMO_SIM_RUNS : [], next_cursor: null };
  }
  return api.get<SimRunPage>(`/lines/${enc(lineId)}/sim-runs`, { query: { limit: 20 } });
}

export async function applyRunToProposal(runId: string): Promise<{ id: string }> {
  if (!API_CONFIGURED) { await pause(200); throw new Error(OFFLINE_SIMULATE); }
  return api.post<{ id: string }>(`/sim-runs/${enc(runId)}/apply-to-proposal`);
}
