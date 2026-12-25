/** Brief 343's routes. Offline (no API configured) they run on ./mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import type { Entry, Status } from "./logic";
import { mockDrafts } from "./mock";

const line = (id: string) => `/lines/${encodeURIComponent(id)}/draft-layout`;

/** Sent on the window when a draft is made, confirmed or replaced, so the "not to scale" notice reads again. */
export const CHANGED = "cl:draft-layout";
const changed = () => { if (typeof window !== "undefined") window.dispatchEvent(new Event(CHANGED)); };

/** `detail` false asks only whether it is to scale: what the notice on every drawing needs. */
export async function getDraft(lineId: string, detail = true): Promise<Status> {
  if (!API_CONFIGURED) return mockDrafts.status(lineId);
  return api.get<Status>(line(lineId), { query: { detail } });
}

export async function createDraft(lineId: string, order: Entry[]): Promise<number> {
  const version = API_CONFIGURED ? (await api.post<{ version: number }>(line(lineId), { body: { order } })).version : await mockDrafts.make(lineId, order);
  changed();
  return version;
}

export async function confirmDraft(lineId: string): Promise<void> {
  if (API_CONFIGURED) await api.post(`${line(lineId)}/confirm`);
  else mockDrafts.confirm(lineId);
  changed();
}

/** `version` holds a real floor plan now: the draft marking ends once that version is published. */
export async function markReplaced(lineId: string, version: number): Promise<void> {
  if (API_CONFIGURED) await api.post(`${line(lineId)}/replaced`, { body: { version } });
  else mockDrafts.replaced(lineId);
  changed();
}

/** The lines of a plant still drawn from a draft. None in the sample. */
export async function draftLines(plantId: string): Promise<string[]> {
  if (!API_CONFIGURED) return [];
  return (await api.get<{ line_ids: string[] }>(`/plants/${encodeURIComponent(plantId)}/draft-layouts`)).line_ids;
}
