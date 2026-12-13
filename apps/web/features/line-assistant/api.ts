/** Line assistant services. Read-only toward plant systems: asking never writes to a PLC, MES or CMMS.
 *  Offline (no API configured) they run on the generated demo answers in ./mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { mockAsk, mockSuggestions } from "./mock";
import type { FeedbackIn, LineAnswer, Suggestions } from "./types";

const enc = encodeURIComponent;

/** Resolves after `ms`, or rejects with an AbortError as soon as `signal` fires (Cancel). */
function pause(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(new DOMException("Cancelled", "AbortError"));
    const t = setTimeout(() => { signal?.removeEventListener("abort", stop); resolve(); }, ms);
    const stop = () => { clearTimeout(t); reject(new DOMException("Cancelled", "AbortError")); };
    signal?.addEventListener("abort", stop, { once: true });
  });
}

export const isCancelled = (e: unknown) => e instanceof DOMException && e.name === "AbortError";

export async function askLine(lineId: string, question: string, signal?: AbortSignal): Promise<LineAnswer> {
  if (!API_CONFIGURED) {
    // "slowly" in the offline question keeps the spinner up long enough to see Cancel (browser spec).
    await pause(/\bslowly\b/i.test(question) ? 8000 : 700, signal);
    return mockAsk(lineId, question.trim());
  }
  return api.post<LineAnswer>(`/lines/${enc(lineId)}/ask`, { body: { question: question.trim() }, signal });
}

export async function getSuggestions(lineId: string): Promise<Suggestions> {
  if (!API_CONFIGURED) { await pause(200); return mockSuggestions(lineId); }
  return api.get<Suggestions>(`/lines/${enc(lineId)}/ask/suggestions`);
}

/** Right / Partly / Wrong on one answer. The server files Partly and Wrong in the review queue (see PR integration
 *  notes: POST /lines/{id}/ask/feedback). Offline the rating is kept for this browser session only. */
export async function sendFeedback(lineId: string, question: string, fb: FeedbackIn): Promise<void> {
  const body = { question, rating: fb.rating, note: fb.note.trim() || null };
  if (!API_CONFIGURED) {
    await pause(250);
    try {
      const k = "rl.ask.feedback.v1";
      const all = JSON.parse(window.sessionStorage.getItem(k) ?? "[]") as unknown[];
      window.sessionStorage.setItem(k, JSON.stringify([...all, { lineId, ...body }].slice(-50)));
    } catch { /* storage unavailable: the rating is simply not kept */ }
    return;
  }
  await api.post(`/lines/${enc(lineId)}/ask/feedback`, { body });
}
