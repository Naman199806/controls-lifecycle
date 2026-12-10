/** Suggestions inbox services (brief 154). Offline (no API configured) they run on an in-memory mock inbox.
 *  Accepting a card records the decision and returns the page to open; nothing else changes. */
import { api, API_CONFIGURED } from "@/lib/api";
import { mockSuggestions, seedSuggestions, type MockSuggestionsDb } from "./mock";
import type { Suggestion, SuggestionAcceptResult, SuggestionPage } from "./types";

let db: MockSuggestionsDb | null = null;
const mock = () => (db ??= { items: seedSuggestions() });
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
const enc = encodeURIComponent;

/** Open cards across every line, newest first, with the open count per kind. */
export async function listSuggestions(cursor?: string, limit = 50): Promise<SuggestionPage> {
  if (!API_CONFIGURED) { await pause(150); return mockSuggestions.page(mock()); }
  return api.get<SuggestionPage>("/suggestions", { query: { status: "open", limit, cursor } });
}

export async function acceptSuggestion(id: string): Promise<SuggestionAcceptResult> {
  if (!API_CONFIGURED) { await pause(250); return mockSuggestions.accept(mock(), id); }
  return api.post<SuggestionAcceptResult>(`/suggestions/${enc(id)}/accept`);
}

export async function rejectSuggestion(id: string, reason: string): Promise<Suggestion> {
  if (!API_CONFIGURED) { await pause(250); return mockSuggestions.reject(mock(), id, reason); }
  return api.post<Suggestion>(`/suggestions/${enc(id)}/reject`, { body: { reason } });
}
