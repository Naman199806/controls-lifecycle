import { api, ApiError } from "./client";
import { MOCK_IMPORT, MOCK_NAMEPLATE, mockCopilot, mockMatch } from "../mock";
import type {
  ChatTurn, CopilotAnswer, Device, IngestResult, Match, NameplateProposal, StoreroomImportResult, StoreroomItem,
} from "../types";

export const API_CONFIGURED = !!process.env.NEXT_PUBLIC_INGEST_URL;

/** True when the server answered 503: no AI provider is set up. */
export function isAiNotConfigured(err: unknown): boolean {
  return err instanceof ApiError && err.status === 503;
}

export async function ingestFile(file: File): Promise<IngestResult> {
  const form = new FormData();
  form.append("file", file);
  return api.post<IngestResult>("/ingest/file", { form });
}

export async function importStoreroom(file: File): Promise<StoreroomImportResult> {
  if (!API_CONFIGURED) return MOCK_IMPORT;
  const form = new FormData();
  form.append("file", file);
  return api.post<StoreroomImportResult>("/storeroom/import", { form });
}

export async function matchSpares(devices: Device[], items: StoreroomItem[]): Promise<Match[]> {
  if (!API_CONFIGURED) return mockMatch(devices, items);
  const r = await api.post<{ matches: Match[] }>("/match", { body: { devices, items } });
  return r.matches;
}

export async function readNameplate(file: File, hint?: string): Promise<NameplateProposal> {
  if (!API_CONFIGURED) return MOCK_NAMEPLATE;
  const form = new FormData();
  form.append("file", file);
  if (hint) form.append("hint", hint);
  return api.post<NameplateProposal>("/nameplate", { form });
}

export async function askCopilot(
  question: string, devices: Device[], items: StoreroomItem[], history: ChatTurn[],
): Promise<CopilotAnswer> {
  if (!API_CONFIGURED) return mockCopilot(question, devices);
  return api.post<CopilotAnswer>("/copilot/ask", {
    body: { question, devices, ...(items.length ? { items } : {}), history },
  });
}
