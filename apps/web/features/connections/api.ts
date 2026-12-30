/** Live plant connections (brief 113). Read-only toward the plant: the collector only reads; these calls set up
 *  the connection, the signal map and the KPI rules. Offline (no API configured) everything runs on ./mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { seededMockStore } from "./mock";
import { programChecksMock, programSuggestionsMock } from "./program-mock";
import type { approveBody, SignalPlan } from "./signal-groups";
import { signalMock } from "./signal-mock";
import type {
  BrowseResult, ConnEvent, Connection, ConnectionKind, Counter, CounterSetting, Health, MachineChecks, MapItem, Preview, ProgramSuggestions,
} from "./types";

const enc = encodeURIComponent;
let mock: ReturnType<typeof seededMockStore> | null = null;
const offline = () => (mock ??= seededMockStore());

export async function listConnections(lineId?: string): Promise<Connection[]> {
  if (!API_CONFIGURED) return offline().list(lineId);
  const out: Connection[] = [];
  let cursor: string | undefined;
  for (let i = 0; i < 20; i++) {
    const page = await api.get<{ items: Connection[]; next_cursor: string | null }>("/connections",
      { query: { line_id: lineId, cursor, limit: 200 } });
    out.push(...page.items);
    if (!page.next_cursor) break;
    cursor = page.next_cursor;
  }
  return out;
}

export async function getConnection(id: string): Promise<Connection> {
  if (!API_CONFIGURED) return offline().get(id);
  return api.get<Connection>(`/connections/${enc(id)}`);
}

export async function createConnection(body: { line_id: string; kind: ConnectionKind; endpoint_label: string },
  lineName: string): Promise<Connection> {
  if (!API_CONFIGURED) return offline().create(body, lineName);
  return api.post<Connection>("/connections", { body });
}

/** Offline only: what the collector's `test` command reports. With an API the collector does this itself. */
export async function simulateCollectorTest(id: string): Promise<Connection> {
  return offline().test(id);
}

export async function getBrowse(id: string, machines: { id: string; name: string }[]): Promise<BrowseResult> {
  if (!API_CONFIGURED) return offline().browse(id, machines);
  return api.get<BrowseResult>(`/connections/${enc(id)}/browse`);
}

export async function getMap(id: string): Promise<MapItem[]> {
  if (!API_CONFIGURED) return offline().getMap(id);
  return (await api.get<{ items: MapItem[] }>(`/connections/${enc(id)}/map`)).items;
}

export async function saveMap(id: string, items: MapItem[]): Promise<MapItem[]> {
  if (!API_CONFIGURED) return offline().putMap(id, items);
  return (await api.put<{ items: MapItem[] }>(`/connections/${enc(id)}/map`, { body: { items } })).items;
}

export async function getPreview(id: string, minutes = 10): Promise<Preview> {
  if (!API_CONFIGURED) return offline().preview(id, minutes);
  return api.get<Preview>(`/connections/${enc(id)}/preview`, { query: { minutes } });
}

export async function setConnectionOn(id: string, on: boolean): Promise<Connection> {
  if (!API_CONFIGURED) return offline().setStatus(id, on);
  return api.post<Connection>(`/connections/${enc(id)}/status`, { body: { on } });
}

export async function setAutoIncident(id: string, open: boolean): Promise<Connection> {
  if (!API_CONFIGURED) return offline().setAutomation(id, open);
  return api.put<Connection>(`/connections/${enc(id)}/automation`, { body: { open_incident_on_fault: open } });
}

export async function getHealth(id: string): Promise<Health> {
  if (!API_CONFIGURED) return offline().health(id);
  return api.get<Health>(`/connections/${enc(id)}/health`);
}

export async function getCounters(id: string): Promise<Counter[]> {
  if (!API_CONFIGURED) return offline().counters(id);
  return (await api.get<{ items: Counter[] }>(`/connections/${enc(id)}/counters`)).items;
}

export async function setCounter(id: string, body: CounterSetting): Promise<Counter> {
  if (!API_CONFIGURED) return offline().setCounter(id, body);
  return api.put<Counter>(`/connections/${enc(id)}/counters`, { body });
}

export async function listEvents(id: string): Promise<ConnEvent[]> {
  if (!API_CONFIGURED) return offline().events(id);
  return (await api.get<{ items: ConnEvent[] }>(`/connections/${enc(id)}/events`)).items;
}

/** Tags that map themselves (brief 281). Suggestions come from the program export the line already uploaded. */
export async function getProgramSuggestions(id: string): Promise<ProgramSuggestions | null> {
  if (!API_CONFIGURED) return programSuggestionsMock();
  try {
    return await api.get<ProgramSuggestions>(`/connections/${enc(id)}/mapping/suggestions`);
  } catch {
    return null;                                  // no program uploaded for this line yet: the name-based editor still works
  }
}

/** The collector's latest 10-minute watch of the saved candidates, or null when none has run. */
export async function getMappingChecks(id: string): Promise<MachineChecks | null> {
  if (!API_CONFIGURED) return programChecksMock();
  try {
    return await api.get<MachineChecks>(`/connections/${enc(id)}/mapping/checks`);
  } catch {
    return null;
  }
}

// ---- Brief 365: approve a line's signals in groups -------------------------------------------------

let sample: ReturnType<typeof signalMock> | null = null;
const samples = () => (sample ??= signalMock());

export async function getSignalPlan(lineId: string): Promise<SignalPlan> {
  if (!API_CONFIGURED) return samples().plan(lineId);
  return api.get<SignalPlan>(`/lines/${enc(lineId)}/signal-groups`);
}

/** Ask the collector to also read the tags that wait for approval, so their values show. */
export async function readWaitingSignals(lineId: string): Promise<void> {
  if (API_CONFIGURED) await api.post(`/lines/${enc(lineId)}/signal-groups/read`);
}

export async function approveSignals(lineId: string, body: ReturnType<typeof approveBody>): Promise<void> {
  if (!API_CONFIGURED) { samples().approve(lineId, body); return; }
  await api.post(`/lines/${enc(lineId)}/signal-groups/approve`, { body });
}

export async function undoApproval(lineId: string, approvalId: string, machineId?: string | null): Promise<void> {
  const body = { approval_id: approvalId, machine_id: machineId ?? null };
  if (!API_CONFIGURED) { samples().undo(lineId, body); return; }
  await api.post(`/lines/${enc(lineId)}/signal-groups/undo`, { body });
}

/** A person says what a spelling in the tag names means; later files and tags use the answer too. */
export async function answerMachineName(name: string, machineId: string): Promise<void> {
  if (!API_CONFIGURED) { samples().answer(name, machineId); return; }
  await api.post("/known-names", { body: { kind: "machine", name, target_id: machineId, same: true } });
}

export async function turnOnApproved(ids: string[]): Promise<void> {
  if (!API_CONFIGURED) { samples().turnOn(); return; }
  for (const id of ids) await setConnectionOn(id, true);
}
