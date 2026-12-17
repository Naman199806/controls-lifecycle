/** In-memory sample data for alert health and tuning when no API is configured (brief 240). Sample data only. */
import type { AlertHealth, AlertKind, LineChoice, LineSettings, LineSettingsBody, MuteAudit, MuteIn, MuteRow } from "./quality-types";
import { KIND_LABEL, untilLabel } from "./quality-logic";

export const MOCK_LINES: LineChoice[] = [{ id: "line-a1", name: "Filler line 1" }, { id: "line-a2", name: "Capper line 2" }];
const SOURCE = "Alert quality rules alert-quality-1.0.0 (packages/rules/src/rules/alert_quality.py); alarm-management ideas from ANSI/ISA-18.2 and EEMUA 191 applied to Racklore's own alerts";
const hoursAgoIso = (h: number) => new Date(Date.now() - h * 3600_000).toISOString();
const inHoursIso = (h: number) => new Date(Date.now() + h * 3600_000).toISOString();
const nameOf = (id: string) => MOCK_LINES.find((l) => l.id === id)?.name ?? "Line";
const tune = (kind: string, line: string) => `/alerts/settings?kind=${kind}&line=${line}`;

let mutes: MuteRow[] = [];
let audit: MuteAudit[] = [];
let seq = 0;
const settings = new Map<string, LineSettingsBody>();
const DEFAULTS: LineSettingsBody = { dedupe_window_minutes: 30, chatter_limit_per_hour: 5, manager_escalate_minutes: 60, utc_offset_minutes: 0, thresholds: {}, quiet_windows: [] };

export function mockHealth(lineId?: string): AlertHealth {
  const all = {
    people: [
      { user_id: "u1", name: "Olga Owner", alerts: 41, per_hour: 1.7, over_target: false },
      { user_id: "u2", name: "Sam Shift lead", alerts: 168, per_hour: 7, over_target: true },
      { user_id: "u3", name: "Ben Backup", alerts: 6, per_hour: 0.25, over_target: false },
    ].sort((a, b) => b.alerts - a.alerts),
    noisiest: [
      { kind: "line_down" as AlertKind, line_id: "line-a2", count: 139 }, { kind: "oee_below_target" as AlertKind, line_id: "line-a1", count: 37 },
      { kind: "review_waiting" as AlertKind, line_id: "line-a1", count: 21 }, { kind: "critical_spare_below_min" as AlertKind, line_id: "line-a1", count: 12 },
      { kind: "unapproved_plc_change" as AlertKind, line_id: "line-a2", count: 6 },
    ].map((n) => ({ ...n, label: KIND_LABEL[n.kind], line_name: nameOf(n.line_id), tune_link: tune(n.kind, n.line_id) })),
    chattering: [{ kind: "line_down" as AlertKind, line_id: "line-a2", fires_last_hour: 9 }].map((c) => ({ ...c, label: KIND_LABEL[c.kind], line_name: nameOf(c.line_id), tune_link: tune(c.kind, c.line_id) })),
    standing: [{ id: "st-1", kind: "review_waiting" as AlertKind, line_id: "line-a1", recipient: "Olga Owner", open_hours: 52 },
      { id: "st-2", kind: "critical_spare_below_min" as AlertKind, line_id: "line-a1", recipient: "Olga Owner", open_hours: 27 }]
      .map((s) => ({ ...s, label: KIND_LABEL[s.kind], line_name: nameOf(s.line_id), tune_link: tune(s.kind, s.line_id) })),
  };
  const keep = <T extends { line_id: string }>(xs: T[]) => (lineId ? xs.filter((x) => x.line_id === lineId) : xs);
  const live = mutes.filter((m) => new Date(m.muted_until) > new Date() && (!lineId || m.line_id === lineId));
  return {
    window_hours: 24, target_per_hour: 6, people: lineId ? all.people.slice(0, 1) : all.people, noisiest: keep(all.noisiest),
    chattering: keep(all.chattering), standing: keep(all.standing), muted: live, source: SOURCE,
  };
}

export function mockMutes(lineId?: string): MuteRow[] {
  return mutes.filter((m) => new Date(m.muted_until) > new Date() && (!lineId || m.line_id === lineId));
}

export function mockMute(b: MuteIn): MuteRow {
  mutes = mutes.filter((m) => !(m.line_id === b.line_id && m.kind === b.kind));
  const until = inHoursIso(b.hours);
  const kind = b.kind;
  const row: MuteRow = { id: `mute-${++seq}`, line_id: b.line_id, line_name: nameOf(b.line_id), kind, label: kind ? KIND_LABEL[kind] : "All rules",
    reason: b.reason.trim(), muted_by: "you", muted_at: new Date().toISOString(), muted_until: until, text: `Muted until ${untilLabel(until)}: ${b.reason.trim()}` };
  mutes = [...mutes, row];
  audit = [{ id: `au-${++seq}`, line_id: b.line_id, kind, action: "mute", actor: "you", reason: row.reason, muted_until: until, at: row.muted_at }, ...audit];
  return row;
}

export function mockEndMute(id: string): MuteRow {
  const row = mutes.find((m) => m.id === id)!;
  mutes = mutes.filter((m) => m.id !== id);
  audit = [{ id: `au-${++seq}`, line_id: row.line_id, kind: row.kind, action: "unmute", actor: "you", reason: row.reason, muted_until: row.muted_until, at: new Date().toISOString() }, ...audit];
  return row;
}

export function mockAudit(lineId: string): MuteAudit[] {
  const seed: MuteAudit = { id: "au-seed", line_id: "line-a2", kind: "line_down", action: "mute", actor: "Sam Shift lead", reason: "Sensor swap, back by lunch", muted_until: hoursAgoIso(20), at: hoursAgoIso(23) };
  return [...audit, seed].filter((a) => a.line_id === lineId);
}

export function mockSettings(lineId: string): LineSettings {
  const s = settings.get(lineId);
  return { line_id: lineId, saved: Boolean(s), ...(s ?? DEFAULTS), source: SOURCE };
}

export function mockSaveSettings(lineId: string, body: LineSettingsBody): LineSettings {
  settings.set(lineId, body);
  return mockSettings(lineId);
}
