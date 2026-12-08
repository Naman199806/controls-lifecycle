/** Incident timeline services. The API decides (server time, append-only events, close-out rules); the web
 *  only shows and sends. Offline (no API configured) the same calls run against ./mock, a synthetic breakdown on
 *  the demo filler, kept in memory for the session. Read-only toward the plant. */
import { api, API_CONFIGURED, createClient } from "@/lib/api";
import * as mock from "./mock";
import type {
  ActionItem, ActionKind, ActionStatus, GenerateResult, Incident, IncidentEvent, IncidentPage, IncidentStatus,
  IncidentView, NewEvent, NewIncident, Prefill, Similar, StatusResult, SummaryVersion,
} from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

export async function listIncidents(opts: { status?: IncidentStatus[]; machineId?: string } = {}): Promise<IncidentPage> {
  if (!API_CONFIGURED) { await pause(150); return { items: mock.mockList(opts.status, opts.machineId), next_cursor: null }; }
  return api.get<IncidentPage>("/incidents", { query: { status: opts.status?.join(","), machine_id: opts.machineId, limit: 200 } });
}

export async function getIncident(id: string): Promise<IncidentView> {
  if (!API_CONFIGURED) { await pause(120); return mock.mockView(id); }
  return api.get<IncidentView>(`/incidents/${enc(id)}`);
}

export async function prefillIncident(o: { machineId?: string | null; code?: string | null; source?: string | null;
  downtimeEventId?: string | null }): Promise<Prefill> {
  if (!API_CONFIGURED) { await pause(150); return mock.mockPrefill(o.machineId ?? null, o.code ?? null, o.source ?? null); }
  return api.get<Prefill>("/incidents/prefill", { query: { machine_id: o.machineId ?? undefined,
    fault_code: o.code ?? undefined, source: o.source ?? undefined, downtime_event_id: o.downtimeEventId ?? undefined } });
}

export async function createIncident(body: NewIncident): Promise<Incident> {
  if (!API_CONFIGURED) { await pause(200); return mock.mockCreate(body); }
  return api.post<Incident>("/incidents", { body });
}

export async function logEvent(id: string, body: NewEvent): Promise<IncidentEvent> {
  if (!API_CONFIGURED) { await pause(120); return mock.mockLog(id, body); }
  return api.post<IncidentEvent>(`/incidents/${enc(id)}/events`, { body });
}

export async function uploadPhoto(id: string, file: File, caption: string, authorName: string | null): Promise<IncidentEvent> {
  if (!API_CONFIGURED) { await pause(200); return mock.mockPhoto(id, file, caption, authorName); }
  const form = new FormData();
  form.set("file", file);
  form.set("caption", caption);
  if (authorName) form.set("author_name", authorName);
  return api.post<IncidentEvent>(`/incidents/${enc(id)}/photos`, { form, timeoutMs: 60_000 });
}

/** An object URL for the photo of a photo event, fetched with the signed-in session (an <img src> could not send
 *  the token). The shared client parses JSON, so a capturing fetch keeps the image bytes. Null when unavailable. */
export async function photoObjectUrl(incidentId: string, e: IncidentEvent): Promise<string | null> {
  if (!API_CONFIGURED) return (e.data.local_url as string | undefined) ?? null;
  let blob: Blob | null = null;
  const client = createClient({
    fetch: async (input, init) => {
      const r = await fetch(input, init);
      if (r.ok) blob = await r.clone().blob();
      return r;
    },
  });
  try {
    await client.get(`/incidents/${enc(incidentId)}/photos/${enc(e.id)}`);
  } catch {
    /* the body is an image, not JSON: the capturing fetch already kept it */
  }
  return blob ? URL.createObjectURL(blob) : null;
}

export async function setIncidentStatus(id: string, status: IncidentStatus, opts: { fixText?: string; note?: string;
  defer?: Array<{ action_id: string; reason: string }> } = {}): Promise<StatusResult> {
  if (!API_CONFIGURED) { await pause(250); return mock.mockStatus(id, status, opts); }
  return api.post<StatusResult>(`/incidents/${enc(id)}/status`, {
    body: { status, fix_text: opts.fixText ?? null, note: opts.note ?? null, defer: opts.defer ?? [] }, timeoutMs: 90_000 });
}

export async function generateSummary(id: string): Promise<GenerateResult> {
  if (!API_CONFIGURED) { await pause(600); return mock.mockGenerate(id); }
  return api.post<GenerateResult>(`/incidents/${enc(id)}/summary/generate`, { timeoutMs: 90_000 });
}

export async function editSummary(id: string, text: string): Promise<SummaryVersion> {
  if (!API_CONFIGURED) { await pause(150); return mock.mockEditSummary(id, text); }
  return api.put<SummaryVersion>(`/incidents/${enc(id)}/summary`, { body: { text } });
}

export async function summaryVersions(id: string): Promise<SummaryVersion[]> {
  if (!API_CONFIGURED) { await pause(100); return mock.mockVersions(id); }
  return (await api.get<{ items: SummaryVersion[] }>(`/incidents/${enc(id)}/summary/versions`)).items;
}

export async function similarIncidents(id: string): Promise<Similar[]> {
  if (!API_CONFIGURED) { await pause(150); return mock.mockSimilar(id); }
  return (await api.get<{ items: Similar[] }>(`/incidents/${enc(id)}/similar`)).items;
}

export async function searchResolved(q: string): Promise<Similar[]> {
  if (!API_CONFIGURED) { await pause(150); return mock.mockSearch(q); }
  return (await api.get<{ items: Similar[] }>("/incidents/search", { query: { q } })).items;
}

export async function addAction(id: string, body: { kind: ActionKind; title: string; due_on?: string | null;
  source_event_id?: string | null }): Promise<ActionItem> {
  if (!API_CONFIGURED) { await pause(150); return mock.mockAddAction(id, body); }
  return api.post<ActionItem>(`/incidents/${enc(id)}/actions`, { body });
}

export async function updateAction(actionId: string, patch: { status?: ActionStatus; due_on?: string | null }): Promise<ActionItem> {
  if (!API_CONFIGURED) { await pause(120); return mock.mockUpdateAction(actionId, patch); }
  return api.patch<ActionItem>(`/incident-actions/${enc(actionId)}`, { body: patch });
}

export async function actionWorkOrder(actionId: string): Promise<ActionItem> {
  if (!API_CONFIGURED) { await pause(200); return mock.mockWorkOrder(actionId); }
  return api.post<ActionItem>(`/incident-actions/${enc(actionId)}/work-order`);
}

/** Open action items for the dashboard (no machine) or one machine page. */
export async function openActionItems(machineId?: string): Promise<ActionItem[]> {
  if (!API_CONFIGURED) { await pause(120); return mock.mockOpenActions(machineId); }
  return (await api.get<{ items: ActionItem[] }>("/incidents/actions/open", { query: { machine_id: machineId } })).items;
}
