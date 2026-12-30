/** Our number beside theirs (brief 369). Reads exports and live rows; the writes store only what a person typed, agreed
 *  or noted, in Racklore. Nothing goes to a plant system. Offline: the synthetic sample, changed in memory only. */
import { api, API_CONFIGURED } from "@/lib/api";
import { sampleAddsUp, sampleLiveCheck } from "./live-sample";
import type { AddsUp, LimitsBody, LiveCheck, LiveShift, MethodBody, NoteBody, TypedBody } from "./live-types";

const path = (lineId: string, tail: string) => `/lines/${encodeURIComponent(lineId)}/kpi-check/${tail}`;
const offline = new Map<string, LiveCheck>();

function held(lineId: string, lineName: string): LiveCheck {
  let got = offline.get(lineId);
  if (!got) {
    got = sampleLiveCheck(lineId, lineName);
    if (lineId !== "line-a1") got = { ...got, shifts: [], missing: ["live_data"], limits: null, earlier_limits: [], method: null };
    offline.set(lineId, got);
  }
  return got;
}

export async function getLiveCheck(lineId: string, lineName: string, range: { from?: string; to?: string } = {}): Promise<LiveCheck> {
  if (!API_CONFIGURED) return structuredClone(held(lineId, lineName));
  const query: Record<string, string> = {};
  if (range.from) query.from = range.from;
  if (range.to) query.to = range.to;
  return api.get<LiveCheck>(path(lineId, "shifts"), { query });
}

export async function getAddsUp(lineId: string, machineId: string, shift: LiveShift): Promise<AddsUp> {
  if (!API_CONFIGURED) return sampleAddsUp(machineId, shift);
  return api.get<AddsUp>(path(lineId, "adds-up"), { query: { machine_id: machineId, shift_start: shift.start } });
}

export async function addNote(lineId: string, body: NoteBody): Promise<void> {
  if (!API_CONFIGURED) {
    const shift = offline.get(lineId)?.shifts.find((s) => s.start === body.shift_start);
    shift?.notes?.push({ metric: body.metric, stance: body.stance, reason: body.reason, name: body.name, at: new Date().toISOString() });
    return;
  }
  await api.post(path(lineId, "notes"), { body });
}

export async function typeTheirs(lineId: string, body: TypedBody): Promise<void> {
  if (!API_CONFIGURED) {
    const shift = offline.get(lineId)?.shifts.find((s) => s.start === body.shift_start);
    if (!shift) return;
    for (const row of shift.metrics) {
      const value = body[row.metric as "good"];
      if (value == null) continue;
      row.theirs = value;
      row.theirs_source = `typed by ${body.name}`;
      row.difference = row.ours == null ? null : Math.round((row.ours - value) * 10) / 10;
      row.not_explained = row.difference;
      row.parts = [];
    }
    shift.status = "no_limits";
    shift.not_compared_reason = null;
    return;
  }
  await api.post(path(lineId, "theirs"), { body });
}

export async function agreeLimits(lineId: string, body: LimitsBody): Promise<void> {
  if (!API_CONFIGURED) {
    const got = offline.get(lineId);
    if (!got) return;
    if (got.limits) got.earlier_limits.unshift(got.limits);
    got.limits = { values: body.values, agreed_by: body.name, at: new Date().toISOString() };
    return;
  }
  await api.post(path(lineId, "limits"), { body });
}

export async function stateMethod(lineId: string, body: MethodBody): Promise<void> {
  if (!API_CONFIGURED) {
    const got = offline.get(lineId);
    if (got) got.method = { values: body.values, agreed_by: body.name, at: new Date().toISOString() };
    return;
  }
  await api.post(path(lineId, "method"), { body });
}
