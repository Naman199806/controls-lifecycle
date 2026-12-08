/** PLC change tracking services (brief 97). Read-only toward plant systems: versions are exported files;
 *  nothing here connects to or writes to a PLC. Offline (no API configured) they run on ./mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { mockAttach, mockDiff, mockImport, mockSummary, mockTimeline, mockVersions, type MockScenario } from "./mock";
import type { AttachResult, DiffSummary, ImportResult, PlcDiff, PlcVersion, Timeline, VersionPage } from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
const never = <T,>() => new Promise<T>(() => {});

async function offline<T>(scenario: MockScenario, make: () => T, ms = 200): Promise<T> {
  if (scenario === "loading") return never();
  await pause(ms);
  if (scenario === "error") throw new Error("Could not load this machine's PLC versions (mock error).");
  return make();
}

export async function listVersions(machineId: string, scenario: MockScenario = "data"): Promise<PlcVersion[]> {
  if (!API_CONFIGURED) return offline(scenario, () => mockVersions(machineId, scenario));
  const page = await api.get<VersionPage>(`/machines/${enc(machineId)}/plc-versions`, { query: { limit: 200 } });
  return page.items;
}

export async function getTimeline(machineId: string, machineName: string, scope: "machine" | "line", lineId: string | null,
  days: number, scenario: MockScenario = "data"): Promise<Timeline> {
  if (!API_CONFIGURED) return offline(scenario, () => mockTimeline(machineId, machineName, scenario, scope));
  const path = scope === "line" && lineId ? `/lines/${enc(lineId)}/plc-timeline` : `/machines/${enc(machineId)}/plc-timeline`;
  return api.get<Timeline>(path, { query: { days } });
}

export async function getDiff(machineId: string, opts: { from?: string | null; to?: string | null; changeId?: string | null;
  includeNoise?: boolean }, scenario: MockScenario = "data"): Promise<PlcDiff> {
  if (!API_CONFIGURED) return offline(scenario, () => mockDiff(machineId, !!opts.includeNoise), 150);
  if (opts.changeId) {
    return api.get<PlcDiff>(`/plc-changes/${enc(opts.changeId)}`, { query: { include_noise: !!opts.includeNoise } });
  }
  return api.get<PlcDiff>(`/machines/${enc(machineId)}/plc-diff`, {
    query: { from: opts.from ?? undefined, to: opts.to ?? undefined, include_noise: !!opts.includeNoise },
  });
}

export async function importVersion(machineId: string, file: File, note: string): Promise<ImportResult> {
  if (!API_CONFIGURED) { await pause(400); return mockImport(machineId, file.name); }
  const form = new FormData();
  form.append("file", file);
  if (note.trim()) form.append("note", note.trim());
  return api.post<ImportResult>(`/machines/${enc(machineId)}/plc-versions`, { form, timeoutMs: 120_000 });
}

export async function setNote(versionId: string, note: string): Promise<PlcVersion> {
  if (!API_CONFIGURED) {
    await pause(150);
    throw new Error("Notes are saved when the app is connected to the API (demo data).");
  }
  return api.patch<PlcVersion>(`/plc-versions/${enc(versionId)}`, { body: { note: note.trim() || null } });
}

export async function attachChange(machineId: string, changeId: string,
  target: { incident_id?: string; problem_report_id?: string }, note: string): Promise<AttachResult> {
  if (!API_CONFIGURED) { await pause(250); return mockAttach(machineId, changeId, target); }
  return api.post<AttachResult>(`/plc-changes/${enc(changeId)}/attach`, { body: { ...target, note: note.trim() || null } });
}

export async function summarise(changeId: string): Promise<DiffSummary> {
  if (!API_CONFIGURED) { await pause(500); return mockSummary(changeId); }
  return api.post<DiffSummary>(`/plc-changes/${enc(changeId)}/summary`);
}
