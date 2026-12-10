/** What changed this week, and why (brief 157). Read-only toward plant systems.
 *  Offline (no API configured) the card runs on the API's real answer for the synthetic sample (./sample.json). */
import { api, API_CONFIGURED } from "@/lib/api";
import { mockPhrase, mockWhatChanged } from "./mock";
import type { WhatChanged, WhatChangedPhrase } from "./types";

const enc = encodeURIComponent;
const pause = (ms = 150) => new Promise((r) => setTimeout(r, ms));

export async function getWhatChanged(lineId: string, asOf?: string): Promise<WhatChanged> {
  if (!API_CONFIGURED) { await pause(); return mockWhatChanged(lineId); }
  return api.get<WhatChanged>(`/lines/${enc(lineId)}/what-changed`, { query: { as_of: asOf } });
}

/** AI rewords the rule's card from the computed facts only; the server falls back to the rule's text. */
export async function phraseWhatChanged(lineId: string, asOf?: string): Promise<WhatChangedPhrase> {
  if (!API_CONFIGURED) { await pause(300); return mockPhrase(lineId); }
  return api.post<WhatChangedPhrase>(`/lines/${enc(lineId)}/what-changed/phrase`, { query: { as_of: asOf } });
}
