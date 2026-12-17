/** In-memory sample data for the phone alerts screens when no API is configured (brief 129). Sample data only. */
import type { AlertEvent, AlertKind, AlertRule, AlertRuleBody, AlertRules } from "./types";

const DEFAULTS: Record<AlertKind, { label: string; unit: string; owner: number | null; on: boolean }> = {
  line_down: { label: "Line down", unit: "minutes", owner: 30, on: true },
  review_waiting: { label: "Review waiting", unit: "hours", owner: 8, on: true },
  unapproved_plc_change: { label: "PLC change not approved", unit: "hours", owner: 1, on: true },
  oee_below_target: { label: "OEE below target", unit: "percent", owner: 65, on: true },
  critical_spare_below_min: { label: "Critical spare below minimum", unit: "pieces", owner: null, on: true },
};

const saved = new Map<string, Map<AlertKind, AlertRuleBody>>();
const acked = new Set<string>();
const resolved = new Set<string>();
const decided = new Map<string, string>();
const hoursAgo = (h: number) => new Date(Date.now() - h * 3600_000).toISOString();

export function mockRules(lineId: string): AlertRules {
  const mine = saved.get(lineId);
  const rules = (Object.keys(DEFAULTS) as AlertKind[]).map((kind): AlertRule => {
    const d = DEFAULTS[kind];
    const s = mine?.get(kind);
    return { kind, label: d.label, unit: d.unit, saved: Boolean(s), threshold: s ? s.threshold : d.owner, enabled: s ? s.enabled : d.on,
      channel: s?.channel ?? "push", quiet_start: s?.quiet_start ?? null, quiet_end: s?.quiet_end ?? null,
      utc_offset_minutes: s?.utc_offset_minutes ?? 0, escalate_after_minutes: s?.escalate_after_minutes ?? 15, daily_cap: s?.daily_cap ?? 10 };
  });
  return { line_id: lineId, role: "owner", rules, source: "Alerting rules alerting-1.0.0 (packages/rules/src/rules/alerting.py)" };
}

export function mockSaveRules(lineId: string, rules: AlertRuleBody[]): AlertRules {
  const m = saved.get(lineId) ?? new Map<AlertKind, AlertRuleBody>();
  for (const r of rules) m.set(r.kind, r);
  saved.set(lineId, m);
  return mockRules(lineId);
}

// Brief 144: each alert opens a page the offline demo has (the line is line-a1; the stop is use case 1, E-415 on the
// cap press; the review alert opens the review queue).
const BASE: AlertEvent[] = [
  { id: "al-1", line_id: "line-a1", line_name: "Filler line 1", kind: "line_down", label: "Line down",
    title: "No response: Filler line 1 was down 40 min", detail: "Cap press stopped on E-415. The line owner has not responded in 16 minutes.",
    deep_link: "/machines/mach-press/troubleshoot?code=E-415", change_request_id: null, escalated: true, reason_note: "", rule: "ALERT-ESCALATE-1",
    source: "Alerting rules alerting-1.0.0 (packages/rules/src/rules/alerting.py)", created_at: hoursAgo(0.3), acknowledged_at: null,
    state: "open", occurrence_count: 7, chattering: true, trip_value: 40, threshold_value: 30, escalated_to_manager: false,
    why: "Line down: 40 minutes reached the threshold of 30 minutes. Rule ALERT-ESCALATE-1.", why_rule_id: "ALERT-ESCALATE-1",
    tune_link: "/alerts/settings?kind=line_down&line=line-a1" },
  { id: "al-2", line_id: "line-a1", line_name: "Filler line 1", kind: "review_waiting", label: "Review waiting",
    title: "Review waiting: E21 guide", detail: "Filler line 1, 9 h", deep_link: "/review",
    change_request_id: "cr-1", escalated: false, reason_note: "", rule: "ALERT-THRESHOLD-1",
    source: "Alerting rules alerting-1.0.0 (packages/rules/src/rules/alerting.py)", created_at: hoursAgo(0.5), acknowledged_at: null,
    state: "open", occurrence_count: 1, chattering: false, trip_value: 9, threshold_value: 8,
    why: "Review waiting: 9 hours reached the threshold of 8 hours. Rule ALERT-THRESHOLD-1.", why_rule_id: "ALERT-THRESHOLD-1",
    tune_link: "/alerts/settings?kind=review_waiting&line=line-a1" },
  { id: "al-3", line_id: "line-a1", line_name: "Filler line 1", kind: "critical_spare_below_min", label: "Critical spare below minimum",
    title: "Critical spare low: 1756-IB16", detail: "0 on the shelf, minimum 2 (Filler line 1)", deep_link: "/spares",
    change_request_id: null, escalated: false, reason_note: "", rule: "ALERT-THRESHOLD-1",
    source: "Alerting rules alerting-1.0.0 (packages/rules/src/rules/alerting.py)", created_at: hoursAgo(26), acknowledged_at: hoursAgo(25),
    state: "acknowledged", occurrence_count: 1, chattering: false, trip_value: 0, threshold_value: 2,
    why: "Critical spare below minimum: 0 pieces is below the threshold of 2 pieces. Rule ALERT-THRESHOLD-1.", why_rule_id: "ALERT-THRESHOLD-1",
    tune_link: "/alerts/settings?kind=critical_spare_below_min&line=line-a1" },
];

export function mockEvents(): AlertEvent[] {
  return BASE.map((e) => {
    const isResolved = resolved.has(e.id);
    const isAcked = acked.has(e.id) || isResolved;
    return { ...e, acknowledged_at: isAcked ? hoursAgo(0) : e.acknowledged_at,
      state: isResolved ? "resolved" : isAcked ? "acknowledged" : e.state };
  });
}
export function mockAck(id: string): AlertEvent {
  acked.add(id);
  return mockEvents().find((e) => e.id === id)!;
}
export function mockResolve(id: string): AlertEvent {
  resolved.add(id);
  return mockEvents().find((e) => e.id === id)!;
}
export function mockReview(crId: string, decision: string): string {
  decided.set(crId, decision);
  return decision === "approve" ? "merged" : "changes_requested";
}
export function mockDecision(crId: string): string | undefined { return decided.get(crId); }
