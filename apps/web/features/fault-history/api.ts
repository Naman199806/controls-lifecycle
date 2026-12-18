/** Fault history services (brief 242). Read-only toward plant systems: nothing here writes to a PLC, MES or CMMS.
 *  Offline (no API configured) they run on ./mock, labelled sample. */
import { api, API_CONFIGURED } from "@/lib/api";
import { plant } from "../tickets/server-store";
import { mockGetFix, mockLastTime, mockSaveFix, mockStats, MOCK_REPEATS, type TicketMeta } from "./mock";
import type { Explained, FaultFix, FixStats, LastTime, RepeatFaults, Subject } from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

const query = (s: Subject) => {
  const q: Record<string, string> = {};
  if (s.ticketId) q.ticket_id = s.ticketId;
  if (s.machineId) q.machine_id = s.machineId;
  if (s.faultCode) q.fault_code = s.faultCode;
  if (s.alarmText) q.alarm_text = s.alarmText;
  return q;
};

export async function getLastTime(s: Subject): Promise<LastTime> {
  if (!API_CONFIGURED) { await pause(120); return mockLastTime(s); }
  return api.get<LastTime>("/fault-history/last-time", { query: query(s) });
}

export async function explainFixes(s: Subject, last: LastTime): Promise<Explained> {
  if (!API_CONFIGURED) {
    await pause(250);
    const lines = last.items.map((f) => ({ text: `${f.fixed_by} ${f.fix_text ? f.fix_text.charAt(0).toLowerCase() + f.fix_text.slice(1) : "wrote down the cause: " + f.cause}.`, cites: [f.id] }));
    return { ai_status: lines.length ? "ok" : "no_fixes", message: null, label: "AI summary (sample text) · explains what people wrote · every line cites a fix · it does not rank causes or judge parts", lines };
  }
  return api.post<Explained>("/fault-history/explain", { body: { ticket_id: s.ticketId ?? null, machine_id: s.machineId ?? null, fault_code: s.faultCode ?? null, alarm_text: s.alarmText ?? null } });
}

export async function getFix(ticketId: string): Promise<FaultFix> {
  if (!API_CONFIGURED) return mockGetFix(ticketId);
  return api.get<FaultFix>(`/tickets/${enc(ticketId)}/fault-fix`);
}

export async function saveFix(t: TicketMeta, body: { your_name: string; cause: string; fix_text: string; parts: string[]; minutes: number | null }): Promise<FaultFix> {
  if (!API_CONFIGURED) { await pause(100); return mockSaveFix(t, body); }
  return api.put<FaultFix>(`/tickets/${enc(t.id)}/fault-fix`, { body });
}

export async function skipFix(t: TicketMeta, yourName: string): Promise<FaultFix> {
  if (!API_CONFIGURED) { await pause(60); return mockSaveFix(t, null); }
  return api.post<FaultFix>(`/tickets/${enc(t.id)}/fault-fix/skip`, { body: { your_name: yourName } });
}

export async function getStats(): Promise<FixStats | null> {
  if (!API_CONFIGURED) return mockStats();
  const id = await plant();
  return id ? api.get<FixStats>(`/plants/${enc(id)}/fault-fix-stats`) : null;
}

export async function getRepeatFaults(lineId: string): Promise<RepeatFaults> {
  if (!API_CONFIGURED) { await pause(120); return MOCK_REPEATS; }
  return api.get<RepeatFaults>(`/lines/${enc(lineId)}/repeat-faults`);
}

export type { TicketMeta };
