/** Fleet calls (brief 302). Offline they run on ./mock. */
import { API_CONFIGURED, api } from "@/lib/api";
import { mockDetail, mockDiagnostics, mockList, mockPause, mockPush, mockReleases, mockRevert, mockRing, mockStage, mockUpdates } from "./mock";
import type { CollectorDetail, CollectorPage, ReleaseList, Ring } from "./types";

const at = (id: string) => `/collector-fleet/${encodeURIComponent(id)}`;

async function offline<T>(value: () => T): Promise<T> {
  await new Promise((r) => setTimeout(r, 120));
  return value();
}

export const listCollectors = () => (API_CONFIGURED ? api.get<CollectorPage>("/collector-fleet") : offline(mockList));
export const getCollector = (id: string) => (API_CONFIGURED ? api.get<CollectorDetail>(at(id)) : offline(() => mockDetail(id)));
export const pushConfig = (id: string, document: Record<string, unknown>, note: string) =>
  API_CONFIGURED ? api.put<CollectorDetail>(`${at(id)}/config`, { body: { document, note } }) : offline(() => mockPush(id, document, note));
export const revertConfig = (id: string, version: number) =>
  API_CONFIGURED ? api.post<CollectorDetail>(`${at(id)}/config/${version}/revert`) : offline(() => mockRevert(id, version));
export const askDiagnostics = (id: string) =>
  API_CONFIGURED ? api.post<CollectorDetail>(`${at(id)}/diagnostics`) : offline(() => mockDiagnostics(id));
export const getBundle = (id: string, bundle: string) =>
  API_CONFIGURED ? api.get<{ bundle: unknown }>(`${at(id)}/diagnostics/${bundle}`) : offline(() => ({ bundle: { sample: true } }));
export const setRing = (id: string, ring: Ring) =>
  API_CONFIGURED ? api.put<CollectorDetail>(`${at(id)}/ring`, { body: { ring } }) : offline(() => mockRing(id, ring));
export const listReleases = () => (API_CONFIGURED ? api.get<ReleaseList>("/collector-fleet/releases") : offline(mockReleases));
export const setStage = (version: string, stage: "all" | "halted") =>
  API_CONFIGURED ? api.post<ReleaseList>(`/collector-fleet/releases/${version}/${stage === "all" ? "promote" : "halt"}`) : offline(() => mockStage(version, stage));
export const setReleasePaused = (version: string, paused: boolean) =>
  API_CONFIGURED ? api.post<ReleaseList>(`/collector-fleet/releases/${version}/${paused ? "pause" : "resume"}`) : offline(() => mockPause(version, paused));
export const setUpdatesPaused = (id: string, paused: boolean) =>
  API_CONFIGURED ? api.put<CollectorDetail>(`${at(id)}/updates`, { body: { paused } }) : offline(() => mockUpdates(id, paused));
