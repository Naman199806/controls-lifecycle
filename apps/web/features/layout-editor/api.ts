/** Brief 307's routes. Offline (no API configured) the same calls run on ./mock, kept for the browser session. */
import { api, API_CONFIGURED } from "@/lib/api";
import { sampleLayout, sampleMachines } from "@/features/line-map/mock";
import { listMachines } from "@/features/plants/api";
import { drawingFrom, openVersion } from "./logic";
import { mockLayouts } from "./mock";
import type { Drawing, Layout, Review, Saved, Version } from "./types";

const base = (lineId: string) => `/lines/${encodeURIComponent(lineId)}/layout`;

export async function listVersions(lineId: string): Promise<Version[]> {
  if (!API_CONFIGURED) return mockLayouts.versions(lineId, lineId.includes("~") ? [] : await listMachines(lineId));
  return (await api.get<{ items: Version[] }>(`${base(lineId)}/versions`, { query: { limit: 20 } })).items;
}

export async function getVersion(lineId: string, version: number): Promise<Saved> {
  if (!API_CONFIGURED) return mockLayouts.get(lineId, version);
  return api.get<Saved>(`${base(lineId)}/versions/${version}`);
}

/** What the editor opens with: the machines, the history, and the draft or published version to work on (or none). */
export async function openEditor(lineId: string, sample = 0) {
  // Offline, a made-up long line is kept apart from the line's own sample, under its own id.
  if (sample && !API_CONFIGURED) {
    const machines = sampleMachines(sample), id = `${lineId}~${sample}`;
    const versions = mockLayouts.versions(id, machines, drawingFrom(sampleLayout(machines)));
    return { lineId: id, machines, versions, saved: mockLayouts.get(id, openVersion(versions)!) };
  }
  const [machines, versions] = await Promise.all([listMachines(lineId), listVersions(lineId)]);
  let version = openVersion(versions);
  // The list is newest first and short: a current version older than all of it is asked for directly.
  if (versions.length && !versions.some((v) => v.current)) {
    const current = API_CONFIGURED ? (await api.get<{ layout: Layout | null }>(base(lineId))).layout : null;
    if (current && versions[0].status !== "draft") version = current.version;
  }
  return { lineId, machines, versions, saved: version === null ? null : await getVersion(lineId, version) };
}

/** `seen` (brief 324): the newest version the person knows of; left out, the save is not checked (a fresh import). */
export async function saveDraft(lineId: string, drawing: Drawing, seen?: { version: number; revision: number }): Promise<Saved> {
  if (!API_CONFIGURED) return mockLayouts.save(lineId, drawing, seen);
  const query = seen ? { base_version: seen.version, base_revision: seen.revision } : undefined;
  return api.put<Saved>(`${base(lineId)}/draft`, { body: drawing, query });
}

export async function updateDraft(lineId: string, version: number, drawing: Drawing, revision?: number): Promise<Saved> {
  if (!API_CONFIGURED) return mockLayouts.update(lineId, version, drawing, revision);
  return api.put<Saved>(`${base(lineId)}/versions/${version}`, { body: drawing, query: { base_revision: revision } });
}

export async function publish(lineId: string, version: number): Promise<Layout> {
  if (!API_CONFIGURED) return mockLayouts.publish(lineId, version);
  return api.post<Layout>(`${base(lineId)}/versions/${version}/publish`);
}

export async function restore(lineId: string, version: number): Promise<Saved> {
  if (!API_CONFIGURED) return mockLayouts.restore(lineId, version);
  return api.post<Saved>(`${base(lineId)}/versions/${version}/restore`);
}

/* Brief 353: names, and sending a draft to someone who may publish it. */
export async function nameVersion(lineId: string, version: number, name: string, version_note: string): Promise<Version> {
  if (!API_CONFIGURED) return mockLayouts.name(lineId, version, name, version_note);
  return api.patch<Version>(`${base(lineId)}/versions/${version}`, { body: { name, version_note } });
}

export async function pendingReview(lineId: string): Promise<Review | null> {
  if (!API_CONFIGURED) return mockLayouts.review(lineId);
  return (await api.get<{ review: Review | null }>(`${base(lineId)}/review`)).review;
}

export async function requestReview(lineId: string, version: number, note: string): Promise<Review> {
  if (!API_CONFIGURED) return mockLayouts.requestReview(lineId, version, note);
  return api.post<Review>(`${base(lineId)}/versions/${version}/review-request`, { body: { note } });
}

export async function sendBack(lineId: string, id: string, reply: string): Promise<Review> {
  if (!API_CONFIGURED) return mockLayouts.sendBack(lineId, id, reply);
  return api.post<Review>(`${base(lineId)}/review/${encodeURIComponent(id)}/send-back`, { body: { reply } });
}
