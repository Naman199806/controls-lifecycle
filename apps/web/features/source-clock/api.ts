/** Source clocks (brief 366). Offline (no API configured) every clock is fine, unless the sample is asked for with
 *  localStorage "racklore.sample.clock" (pictures and browser specs): a list of clocks. */
import { API_CONFIGURED, api } from "@/lib/api";
import type { Clock } from "./types";

const enc = encodeURIComponent;
const KEY = "racklore.sample.clock";

function sample(): Clock[] {
  const raw = typeof window === "undefined" ? null : window.localStorage.getItem(KEY);
  return raw ? (JSON.parse(raw) as Clock[]) : [];
}

export async function getClocks(of: { lineId?: string; machineId?: string }): Promise<Clock[]> {
  if (!API_CONFIGURED) return sample();
  const got = await api.get<{ items: Clock[] }>("/clocks", { query: { line_id: of.lineId, machine_id: of.machineId } });
  return got.items;
}

function change(id: string, edit: (c: Clock) => Clock): Clock {
  const next = sample().map((c) => (c.connection_id === id ? edit(c) : c));
  window.localStorage.setItem(KEY, JSON.stringify(next));
  return next.find((c) => c.connection_id === id)!;
}

export async function acceptCorrection(id: string, seconds: number, from: string): Promise<Clock> {
  if (!API_CONFIGURED) {
    return change(id, (c) => ({ ...c, residual_s: c.offset_s == null ? null : c.offset_s - seconds,
      correction: { seconds, from_ts: from, until_ts: null, accepted_at: from } }));
  }
  return api.post<Clock>(`/connections/${enc(id)}/clock-correction`, { body: { seconds, from } });
}

export async function endCorrection(id: string, at: string): Promise<Clock> {
  if (!API_CONFIGURED) {
    return change(id, (c) => ({ ...c, residual_s: c.offset_s, correction: c.correction && { ...c.correction, until_ts: at } }));
  }
  return api.post<Clock>(`/connections/${enc(id)}/clock-correction/end`, { body: { at } });
}

export async function undoCorrection(id: string): Promise<Clock> {
  if (!API_CONFIGURED) return change(id, (c) => ({ ...c, residual_s: c.offset_s, correction: null }));
  return api.delete<Clock>(`/connections/${enc(id)}/clock-correction`);
}
