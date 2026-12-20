/** Handover API calls (brief 289). Offline (no API configured) they run on the sample data in ./mock. */
import { API_CONFIGURED, api } from "@/lib/api";
import { mockBuild, mockChange, mockHandovers, mockWaiting } from "./mock";
import type { Handover, HandoverPage, HandoverWaiting } from "./types";

export interface HandoverText { text: string }

const enc = encodeURIComponent;

export async function listHandovers(lineId: string, o: { q?: string; cursor?: string | null } = {}): Promise<HandoverPage> {
  if (!API_CONFIGURED) {
    const q = (o.q ?? "").trim().toLowerCase();
    const items = mockHandovers().filter((h) => !q || `${h.summary} ${h.lead_note ?? ""} ${h.voice_note ?? ""} ${h.items.map((i) => i.text).join(" ")}`.toLowerCase().includes(q));
    return { items, next_cursor: null };
  }
  return api.get<HandoverPage>(`/lines/${enc(lineId)}/handovers`, { query: { q: o.q || undefined, cursor: o.cursor ?? undefined, limit: 20 } });
}

export async function waitingHandovers(lineId: string): Promise<HandoverWaiting[]> {
  if (!API_CONFIGURED) return mockWaiting();
  return api.get<HandoverWaiting[]>(`/lines/${enc(lineId)}/handovers/waiting`);
}

export async function buildHandover(lineId: string, w: { shift_name: string; start_at: string; end_at: string }): Promise<Handover> {
  if (!API_CONFIGURED) return mockBuild(w.shift_name, w.start_at, w.end_at);
  return api.post<Handover>(`/lines/${enc(lineId)}/handovers`, { body: w });
}

export async function saveNotes(id: string, notes: { lead_note?: string; voice_note?: string }): Promise<Handover> {
  if (!API_CONFIGURED) return mockChange(id, (h) => ({ ...h, lead_note: notes.lead_note ?? h.lead_note, voice_note: notes.voice_note ?? h.voice_note }));
  return api.patch<Handover>(`/handovers/${enc(id)}`, { body: notes });
}

export async function signHandover(id: string, name: string): Promise<Handover> {
  if (!API_CONFIGURED) {
    return mockChange(id, (h) => ({ ...h, status: "signed", signed_name: name, signed_at: new Date().toISOString(), can_edit: false, can_sign: false, can_acknowledge: true }));
  }
  return api.post<Handover>(`/handovers/${enc(id)}/sign`, { body: { name } });
}

export async function acknowledgeHandover(id: string, name: string): Promise<Handover> {
  if (!API_CONFIGURED) {
    return mockChange(id, (h) => ({ ...h, status: "acknowledged", acknowledged_name: name, acknowledged_at: new Date().toISOString(), can_acknowledge: false }));
  }
  return api.post<Handover>(`/handovers/${enc(id)}/acknowledge`, { body: { name } });
}

/** The handover as plain text (summary, each line with its link, the notes) for a chat message or the weekly review. */
export async function getHandoverText(id: string): Promise<string> {
  if (!API_CONFIGURED) {
    const h = mockHandovers().find((x) => x.id === id);
    return h ? [`Handover, shift ${h.shift_name}`, h.summary, "", ...h.items.map((i) => `- ${i.text} (${i.href})`), h.lead_note ? `\nLead's note: ${h.lead_note}` : ""].join("\n") : "";
  }
  return (await api.get<HandoverText>(`/handovers/${enc(id)}/text`)).text;
}
