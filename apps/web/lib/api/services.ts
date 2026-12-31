import { api, ApiError } from "./client";
import { runJob } from "./jobs";
import { MOCK_IMPORT, MOCK_NAMEPLATE, MOCK_RESULT, mockCopilot, mockMatch } from "../mock";
import { mockVerdict } from "../mock-verdict";
import { mockRisk } from "../../features/risk/mock-risk";
import { mockMigrationPlan } from "../../features/migration/mock-migration";
import type { MigrationPlanRequest, MigrationPlanResponse, RiskDevicesRequest, RiskDevicesResponse } from "../types";
import type {
  CandidateIn, ChatTurn, CopilotAnswer, Device, JobState, Verdict, IngestResult, Match, NameplateProposal, StoreroomImportResult, StoreroomItem,
} from "../types";

export const API_CONFIGURED = !!process.env.NEXT_PUBLIC_INGEST_URL;

/** True when no model will answer: the company has AI off (403 AI_OFF) or none is set up (503). */
export function isAiNotConfigured(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 503 || err.code === "AI_OFF");
}

export interface JobCallbacks {
  /** Called with queued / running / succeeded / failed while a background job runs. */
  onState?: (s: JobState) => void;
  signal?: AbortSignal;
}

const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** Offline: walk the same job states the API would report, then return the demo result. */
async function mockJob<T>(result: T, cb: JobCallbacks): Promise<T> {
  for (const s of ["queued", "running"] as const) {
    cb.onState?.(s);
    await pause(400);
  }
  cb.onState?.("succeeded");
  return result;
}

/** Uploads go through POST /jobs/ingest and are polled; an API without /jobs (404)
 *  falls back to the synchronous POST /ingest/file. */
export async function ingestFile(file: File, cb: JobCallbacks = {}): Promise<IngestResult> {
  if (!API_CONFIGURED) return mockJob(MOCK_RESULT, cb);
  const form = new FormData();
  form.append("file", file);
  const r = await runJob<IngestResult>(api, "ingest", form, cb);
  if (r !== null) return r;
  return api.post<IngestResult>("/ingest/file", { form, signal: cb.signal });
}

export async function importStoreroom(file: File, decimal?: "." | ","): Promise<StoreroomImportResult> {
  if (!API_CONFIGURED) return MOCK_IMPORT;
  const form = new FormData();
  form.append("file", file);
  if (decimal) form.append("decimal", decimal);
  return api.post<StoreroomImportResult>("/storeroom/import", { form });
}

export async function matchSpares(devices: Device[], items: StoreroomItem[]): Promise<Match[]> {
  if (!API_CONFIGURED) return mockMatch(devices, items);
  const r = await api.post<{ matches: Match[] }>("/match", { body: { devices, items } });
  return r.matches;
}

export async function readNameplate(file: File, hint?: string, cb: JobCallbacks = {}): Promise<NameplateProposal> {
  if (!API_CONFIGURED) return mockJob(MOCK_NAMEPLATE, cb);
  const form = new FormData();
  form.append("file", file);
  if (hint) form.append("hint", hint);
  const r = await runJob<NameplateProposal>(api, "nameplate", form, cb);
  if (r !== null) return r;
  return api.post<NameplateProposal>("/nameplate", { form, signal: cb.signal });
}

/** Deterministic, rule-based replacement check (POST /verdict). Never AI. */
export async function checkReplacement(
  installed: Device, candidate: CandidateIn, context?: { controller_firmware?: string | null },
): Promise<Verdict> {
  if (!API_CONFIGURED) return mockVerdict(installed, candidate);
  return api.post<Verdict>("/verdict", { body: { installed, candidate, ...(context ? { context } : {}) } });
}

export async function askCopilot(
  question: string, devices: Device[], items: StoreroomItem[], history: ChatTurn[],
): Promise<CopilotAnswer> {
  if (!API_CONFIGURED) return mockCopilot(question, devices);
  return api.post<CopilotAnswer>("/copilot/ask", {
    body: { question, devices, ...(items.length ? { items } : {}), history },
  });
}

/** POST /risk/devices: deterministic risk scores per device plus a machine roll-up. */
export async function scoreRisk(req: RiskDevicesRequest): Promise<RiskDevicesResponse> {
  if (!API_CONFIGURED) return mockRisk(req);
  return api.post<RiskDevicesResponse>("/risk/devices", { body: req });
}

/** Ranked migration options plus an AI-written plan. Verdicts in `ranked` come from the rule engine. */
export async function planMigration(req: MigrationPlanRequest): Promise<MigrationPlanResponse> {
  if (!API_CONFIGURED) return mockMigrationPlan(req);
  return api.post<MigrationPlanResponse>("/migration/plan", { body: req });
}
