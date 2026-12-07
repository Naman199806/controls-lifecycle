import { MOCK_IMPORT, MOCK_NAMEPLATE, mockCopilot, mockMatch } from "./mock";
import type { ChatTurn, CopilotAnswer, Device, Match, NameplateProposal, StoreroomImportResult, StoreroomItem } from "./types";

const URL_BASE = process.env.NEXT_PUBLIC_INGEST_URL?.replace(/\/$/, "");

export const API_CONFIGURED = !!URL_BASE;

/** Thrown for 503 "AI provider not configured" so screens can show a dedicated state. */
export class AiNotConfigured extends Error {
  constructor() { super("AI not configured"); }
}

function headers(json: boolean): HeadersInit {
  const h: Record<string, string> = {};
  if (json) h["Content-Type"] = "application/json";
  if (process.env.NEXT_PUBLIC_INGEST_API_KEY) h["X-API-Key"] = process.env.NEXT_PUBLIC_INGEST_API_KEY;
  return h;
}

async function call<T>(path: string, init: RequestInit, ai = false): Promise<T> {
  const res = await fetch(`${URL_BASE}${path}`, init);
  if (ai && res.status === 503) throw new AiNotConfigured();
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const j = await res.json();
      if (j?.detail) msg += `: ${typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail)}`;
    } catch {}
    throw new Error(msg);
  }
  return (await res.json()) as T;
}

export async function importStoreroom(file: File): Promise<StoreroomImportResult> {
  if (!URL_BASE) return MOCK_IMPORT;
  const body = new FormData();
  body.append("file", file);
  return call("/storeroom/import", { method: "POST", body, headers: headers(false) });
}

export async function matchSpares(devices: Device[], items: StoreroomItem[]): Promise<Match[]> {
  if (!URL_BASE) return mockMatch(devices, items);
  const r = await call<{ matches: Match[] }>("/match", { method: "POST", body: JSON.stringify({ devices, items }), headers: headers(true) });
  return r.matches;
}

export async function readNameplate(file: File, hint?: string): Promise<NameplateProposal> {
  if (!URL_BASE) return MOCK_NAMEPLATE;
  const body = new FormData();
  body.append("file", file);
  if (hint) body.append("hint", hint);
  return call("/nameplate", { method: "POST", body, headers: headers(false) }, true);
}

export async function askCopilot(question: string, devices: Device[], items: StoreroomItem[], history: ChatTurn[]): Promise<CopilotAnswer> {
  if (!URL_BASE) return mockCopilot(question, devices);
  const payload = { question, devices, ...(items.length ? { items } : {}), history };
  return call("/copilot/ask", { method: "POST", body: JSON.stringify(payload), headers: headers(true) }, true);
}
