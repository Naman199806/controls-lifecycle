/** Line assistant services. Read-only toward plant systems: asking never writes to a PLC, MES or CMMS.
 *  Offline (no API configured) they run on the generated demo answers in ./mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { mockAsk, mockSuggestions } from "./mock";
import type { LineAnswer, Suggestions } from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

export async function askLine(lineId: string, question: string): Promise<LineAnswer> {
  if (!API_CONFIGURED) { await pause(700); return mockAsk(lineId, question.trim()); }
  return api.post<LineAnswer>(`/lines/${enc(lineId)}/ask`, { body: { question: question.trim() } });
}

export async function getSuggestions(lineId: string): Promise<Suggestions> {
  if (!API_CONFIGURED) { await pause(200); return mockSuggestions(lineId); }
  return api.get<Suggestions>(`/lines/${enc(lineId)}/ask/suggestions`);
}
