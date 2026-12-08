/** Answer accuracy services (brief 120). Read-only toward plant systems: recording an answer or a verdict never
 *  writes to a PLC, MES or CMMS. Offline (no API configured) they run on the in-memory mock in ./mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import type { AnswerCheck, CheckIn, FeedbackOut, Verdict } from "@/components/answers/types";
import { cleanCitations } from "@/components/answers/logic";
import { mockAccuracy, mockCheck, mockFeedback } from "./mock";
import type { LineAccuracy } from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** Check every citation against the machine's files and record the answer, before it is shown. */
export async function checkAnswer(body: CheckIn): Promise<AnswerCheck> {
  const b = { ...body, citations: cleanCitations(body.citations) };
  if (!API_CONFIGURED) { await pause(350); return mockCheck(b); }
  return api.post<AnswerCheck>("/answers/check", { body: b });
}

export async function sendFeedback(answerId: string, verdict: Verdict, whatWrong: string | null): Promise<FeedbackOut> {
  const body = { verdict, what_wrong: whatWrong?.trim() || null };
  if (!API_CONFIGURED) { await pause(200); return mockFeedback(answerId, verdict, body.what_wrong); }
  return api.post<FeedbackOut>(`/answers/${enc(answerId)}/feedback`, { body });
}

export async function getLineAccuracy(lineId: string, weeks = 12): Promise<LineAccuracy> {
  if (!API_CONFIGURED) { await pause(250); return mockAccuracy(lineId); }
  return api.get<LineAccuracy>(`/lines/${enc(lineId)}/accuracy`, { query: { weeks } });
}
