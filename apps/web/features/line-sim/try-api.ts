/** Try a change (brief 347). The numbers come from rules.line_sim on the API. Offline (no API configured) the demo
 *  line answers with sample tries made by the same engine (./try-demo), and kept estimates live for the session. */
import { api, API_CONFIGURED } from "@/lib/api";
import { DEMO_LINE_ID } from "@/features/kpis/demo-data";
import type { ProjectEstimate, TryIn, TryOut } from "./try-types";

const enc = encodeURIComponent;
const pause = (ms = 200) => new Promise((r) => setTimeout(r, ms));
export const OFFLINE_TRY =
  "Sample data: other amounts need the API (the engine runs there). Try 50% or 500 parts here.";

export async function tryChange(lineId: string, body: TryIn): Promise<TryOut> {
  if (API_CONFIGURED) return api.post<TryOut>(`/lines/${enc(lineId)}/try-change`, { body, timeoutMs: 120_000 });
  const { mockTry } = await import("./try-mock");
  await pause(300);
  const hit = lineId === DEMO_LINE_ID ? mockTry(body) : null;
  if (!hit) throw new Error(OFFLINE_TRY);
  return hit;
}

export async function keepTry(lineId: string, a: TryOut, title: string, owner: string): Promise<{ project_id: string }> {
  if (API_CONFIGURED) {
    return api.post(`/lines/${enc(lineId)}/try-change/keep`, { body: { run_id: a.run_id, title, owner_name: owner } });
  }
  const { mockKeep } = await import("./try-mock");
  await pause();
  return mockKeep(lineId, a, title, owner);
}

export async function getProjectEstimate(projectId: string): Promise<ProjectEstimate> {
  if (API_CONFIGURED) return api.get<ProjectEstimate>(`/projects/${enc(projectId)}/estimate`);
  const { mockEstimate } = await import("./try-mock");
  await pause(150);
  return mockEstimate(projectId);
}
