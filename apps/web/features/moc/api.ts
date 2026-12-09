/** Management-of-change services (brief 125). Read-only toward plant systems: nothing here writes to a PLC, MES or
 *  CMMS; an unapproved PLC change is only flagged. Offline (no API configured) they run on the mock in ./mock. */
import { API_CONFIGURED, api, createClient } from "@/lib/api";
import { listMachines } from "@/features/plants/api";
import { registerPath } from "./logic";
import * as M from "./mock";
import type {
  Moc, MocDecision, MocFmeaOption, MocForm, MocKpiCheck, MocMachine, MocStatus, UnapprovedList,
} from "./types";

const enc = encodeURIComponent;
const pause = (ms = 150) => new Promise((r) => setTimeout(r, ms));
interface Page<T> { items: T[]; next_cursor: string | null }

export async function listMoc(lineId: string, status?: MocStatus): Promise<Moc[]> {
  if (!API_CONFIGURED) { await pause(); return M.mockList(status); }
  return (await api.get<Page<Moc>>(`/lines/${enc(lineId)}/moc`, { query: { status, limit: 100 } })).items;
}

export async function getMoc(id: string): Promise<Moc> {
  if (!API_CONFIGURED) { await pause(); return M.mockGet(id); }
  return api.get<Moc>(`/moc/${enc(id)}`);
}

export async function createMoc(lineId: string, f: MocForm): Promise<Moc> {
  if (!API_CONFIGURED) { await pause(); return M.mockCreate(f); }
  return api.post<Moc>(`/lines/${enc(lineId)}/moc`, { body: {
    kind: f.kind, title: f.title.trim(), reason: f.reason.trim(), machine_ids: f.machine_ids,
    risk_notes: f.risk_notes.trim() || null, fmea_row_ids: f.fmea_row_ids, rollback_plan: f.rollback_plan.trim() || null,
    safety: f.safety, your_name: f.your_name.trim(), submit: f.submit } });
}

export async function submitMoc(id: string): Promise<Moc> {
  if (!API_CONFIGURED) { await pause(); return M.mockSubmit(id); }
  return api.post<Moc>(`/moc/${enc(id)}/submit`, { body: {} });
}

export async function decideMoc(id: string, decision: MocDecision, comment: string | null): Promise<Moc> {
  if (!API_CONFIGURED) { await pause(); return M.mockDecide(id, decision, comment); }
  return api.post<Moc>(`/moc/${enc(id)}/decisions`, { body: { decision, comment } });
}

export async function markImplemented(id: string): Promise<Moc> {
  if (!API_CONFIGURED) { await pause(); return M.mockImplemented(id); }
  return api.post<Moc>(`/moc/${enc(id)}/implemented`);
}

export async function linkChange(id: string, plcChangeId: string): Promise<Moc> {
  if (!API_CONFIGURED) { await pause(); return M.mockLink(id, plcChangeId); }
  return api.post<Moc>(`/moc/${enc(id)}/links`, { body: { plc_change_id: plcChangeId } });
}

export async function kpiCheck(id: string): Promise<MocKpiCheck> {
  if (!API_CONFIGURED) { await pause(); return M.mockKpi(); }
  return api.get<MocKpiCheck>(`/moc/${enc(id)}/kpi-check`);
}

export async function verifyMoc(id: string, note: string, withKpi: boolean): Promise<Moc> {
  if (!API_CONFIGURED) { await pause(); return M.mockVerify(id, note, withKpi); }
  return api.post<Moc>(`/moc/${enc(id)}/verify`, { body: { note, kpi_check: withKpi } });
}

export async function unapproved(lineId: string): Promise<UnapprovedList> {
  if (!API_CONFIGURED) { await pause(); return M.mockUnapproved(); }
  return api.get<UnapprovedList>(`/lines/${enc(lineId)}/moc/unapproved`);
}

export async function lineMachines(lineId: string): Promise<MocMachine[]> {
  if (!API_CONFIGURED) { await pause(50); return M.mockMachines(); }
  return (await listMachines(lineId)).map((m) => ({ id: m.id, name: m.name }));
}

/** PFMEA rows the request can cite. The FMEA list endpoints belong to the engineering library; offline: samples. */
export async function fmeaOptions(lineId: string, machineIds: string[]): Promise<MocFmeaOption[]> {
  if (!API_CONFIGURED) { await pause(50); return M.mockFmea(machineIds); }
  const qs = machineIds.map((m) => `machine_id=${enc(m)}`).join("&");
  return api.get<MocFmeaOption[]>(`/lines/${enc(lineId)}/moc/fmea-rows${qs ? `?${qs}` : ""}`);
}

function save(blob: Blob, name: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = name;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/** Download the audit register (CSV or PDF) through the shared client; offline: a sample CSV. */
export async function downloadRegister(lineId: string, format: "csv" | "pdf", status?: MocStatus): Promise<string> {
  const stem = `moc-register-${new Date().toISOString().slice(0, 10)}`;
  if (!API_CONFIGURED) {
    save(new Blob([M.mockRegisterCsv()], { type: "text/csv" }), `${stem}.csv`);
    return `${stem}.csv`;
  }
  let blob: Blob | null = null;
  const client = createClient({
    fetch: async (input, init) => {
      const res = await fetch(input, init);
      if (!res.ok) return res;
      blob = await res.blob();
      return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
    },
    timeoutMs: 120_000,
  });
  await client.get(registerPath(lineId, format, status));
  if (blob) save(blob, `${stem}.${format}`);
  return `${stem}.${format}`;
}
