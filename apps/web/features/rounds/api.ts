/**
 * Operator rounds client (brief 218). With the API configured it calls routes/rounds.py; without one it runs on ./mock.
 * The last list per plant is kept on the phone, and the photos of what good looks like in IndexedDB, so a round can be
 * done with no signal. Templates themselves are written and approved through the line book (../line-book/api).
 */
import { api, API_CONFIGURED } from "../../lib/api";
import { idbStore } from "../floor/idb";
import { mockCompliance, mockLink, mockRounds, mockSchedule, mockSync, type MakeTicket } from "./mock";
import type { Compliance, RunIn, RunResult, Rounds, Schedule } from "./types";

const enc = encodeURIComponent;
const cacheKey = (plantId: string, lineId?: string) => `racklore.rounds.cache.v1.${plantId}.${lineId ?? ""}`;
const keep = (key: string, v: Rounds) => { try { window.localStorage.setItem(key, JSON.stringify(v)); } catch { /* full */ } };

export async function listRounds(plantId: string, lineId?: string, area?: string): Promise<Rounds & { fromCache?: boolean }> {
  const key = `${cacheKey(plantId, lineId)}${area ? `.${area}` : ""}`;
  try {
    if (!API_CONFIGURED) {
      const sample = await mockRounds(plantId, lineId);
      keep(key, sample);
      return sample;
    }
    const out = await api.get<Rounds>(`/plants/${enc(plantId)}/rounds`, { query: { line_id: lineId, area } });
    keep(key, out);
    for (const r of out.rounds) for (const c of r.checkpoints) if (c.good_photo) void goodPhoto(c.good_photo);
    return out;
  } catch (e) {
    const saved = window.localStorage.getItem(key);
    if (saved) return { ...(JSON.parse(saved) as Rounds), fromCache: true };
    throw e;
  }
}

export async function goodPhoto(ref: string): Promise<Blob | null> {
  const have = await idbStore.getPhoto(`good:${ref}`).catch(() => null);
  if (have || !API_CONFIGURED) return have;
  try {
    const { data_url } = await api.get<{ data_url: string }>(`/rounds/photos/${enc(ref)}`);
    const blob = await (await fetch(data_url)).blob();
    await idbStore.putPhoto(`good:${ref}`, blob).catch(() => undefined);
    return blob;
  } catch { return null; }
}

export async function setSchedule(sectionId: string, body: Schedule): Promise<Schedule> {
  if (!API_CONFIGURED) return mockSchedule(sectionId, body);
  return api.put<Schedule>(`/rounds/${enc(sectionId)}/schedule`, { body });
}

export async function syncRuns(plantId: string, items: RunIn[], makeTicket: MakeTicket): Promise<RunResult[]> {
  if (!API_CONFIGURED) return mockSync(plantId, items, makeTicket);
  return (await api.post<{ results: RunResult[] }>("/rounds/sync", { body: { items } })).results;
}

export async function getCompliance(plantId: string, lineId: string | undefined, days: number, area?: string): Promise<Compliance> {
  if (!API_CONFIGURED) return mockCompliance(plantId, lineId, days);
  return api.get<Compliance>(`/plants/${enc(plantId)}/rounds/compliance`, { query: { line_id: lineId, days, area } });
}

export async function linkTrend(t: { section_id: string; checkpoint_id: string; machine_id: string | null },
  to: { ticket: { id: string; number: number } } | { project: { id: string; title: string } }): Promise<void> {
  const ticket = "ticket" in to ? to.ticket : null, project = "project" in to ? to.project : null;
  if (!API_CONFIGURED) {
    mockLink({ ...t, ticket_id: ticket?.id ?? null, ticket_number: ticket?.number ?? null, project_id: project?.id ?? null, project_title: project?.title ?? null });
    return;
  }
  await api.post("/rounds/trends/link", { body: { ...t, ticket_id: ticket?.id ?? null, project_id: project?.id ?? null } });
}
