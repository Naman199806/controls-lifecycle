/** Work-order services. Read-only toward the CMMS: we import its exports, never write back.
 *  Offline (no API configured) they run on the browser-only mock in ./mock. */
import { api, API_CONFIGURED, type JobCallbacks } from "@/lib/api";
import { runJob } from "@/lib/api/jobs";
import type { JobAccepted } from "@/lib/types";
import { optionFields } from "./logic";
import { mockHistory, mockImport, mockPreview, mockUnmatched } from "./mock";
import type { ImportOptions, WorkOrder, WorkOrderImport, WorkOrderPage, WorkOrderPreview } from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

function form(file: File, o: ImportOptions): FormData {
  const f = new FormData();
  f.append("file", file);
  for (const [k, v] of Object.entries(optionFields(o))) f.append(k, v);
  return f;
}

export async function previewWorkOrders(file: File, o: ImportOptions): Promise<WorkOrderPreview> {
  if (!API_CONFIGURED) { await pause(250); return mockPreview(await file.text(), o); }
  return api.post<WorkOrderPreview>("/work-orders/preview", { form: form(file, o) });
}

/** Small files import synchronously (200); large ones come back as a job (202) that we poll. */
export async function importWorkOrders(file: File, o: ImportOptions, cb: JobCallbacks = {}): Promise<WorkOrderImport> {
  if (!API_CONFIGURED) {
    const p = mockPreview(await file.text(), o);
    for (const s of ["queued", "running"] as const) { cb.onState?.(s); await pause(350); }
    cb.onState?.("succeeded");
    return mockImport(file.name, p);
  }
  const body = form(file, o);
  const first = await api.post<WorkOrderImport | JobAccepted>("/work-orders/import", { form: body, signal: cb.signal });
  if (!("job_id" in first)) return first;
  const accepted = first;
  const result = await runJob<WorkOrderImport>(
    { get: (p, opt) => api.get(p, opt), post: async <T,>() => accepted as unknown as T },
    "/work-orders/import", body, cb);
  if (result === null) throw new Error("The import job could not be started.");
  return result;
}

export async function listDeviceWorkOrders(deviceId: string): Promise<WorkOrder[]> {
  if (!API_CONFIGURED) { await pause(250); return mockHistory(); }
  return (await api.get<WorkOrderPage>(`/devices/${enc(deviceId)}/work-orders`, { query: { limit: 100 } })).items;
}

/** The offline demo machine whose devices the sample work orders name. */
export const DEMO_HISTORY_MACHINE = "mach-filler";

export async function listMachineWorkOrders(machineId: string): Promise<WorkOrder[]> {
  // Brief 144: the demo history is the filler cell's Ethernet bridge (1756-ENBT); every machine used to get the same
  // three orders with no machine, so My work listed them once per machine as "Machine" and opened the import page.
  if (!API_CONFIGURED) { await pause(250); return machineId === DEMO_HISTORY_MACHINE ? mockHistory().map((o) => ({ ...o, machine_id: machineId })) : []; }
  return (await api.get<WorkOrderPage>(`/machines/${enc(machineId)}/work-orders`, { query: { limit: 100 } })).items;
}

export async function listUnmatchedWorkOrders(cursor?: string): Promise<WorkOrderPage> {
  if (!API_CONFIGURED) { await pause(250); return { items: mockUnmatched(), next_cursor: null }; }
  return api.get<WorkOrderPage>("/work-orders/unmatched", { query: { limit: 50, cursor } });
}

export async function matchWorkOrder(id: string, target: { machine_id?: string; device_id?: string }): Promise<WorkOrder> {
  if (!API_CONFIGURED) {
    await pause(250);
    const w = mockUnmatched().find((x) => x.id === id) ?? mockUnmatched()[0];
    return { ...w, ...target, match_status: "manual", match_method: "manual", match_reason: "matched by a person" };
  }
  return api.put<WorkOrder>(`/work-orders/${enc(id)}/match`, { body: target });
}
