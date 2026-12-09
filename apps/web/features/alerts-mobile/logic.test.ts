import assert from "node:assert/strict";
import { test } from "node:test";
import { ageLabel, offsetFromBrowser, pushSupport, quietLabel, ruleSentence, safeLink, sortInbox, toBody, urlBase64ToBytes, validateRule } from "./logic";
import type { AlertEvent, AlertRule } from "./types";

const rule = (o: Partial<AlertRule> = {}): AlertRule => ({
  kind: "line_down", label: "Line down", unit: "minutes", saved: false, threshold: 30, enabled: true, channel: "push",
  quiet_start: null, quiet_end: null, utc_offset_minutes: 0, escalate_after_minutes: 15, daily_cap: 10, ...o });
const ev = (o: Partial<AlertEvent>): AlertEvent => ({
  id: "x", line_id: "l", line_name: "Filler", kind: "line_down", label: "Line down", title: "t", detail: "", deep_link: "/",
  change_request_id: null, escalated: false, reason_note: "", rule: "r", source: "s", created_at: "2026-12-08T14:00:00Z",
  acknowledged_at: null, ...o });

test("rule sentences read in plain words", () => {
  assert.equal(ruleSentence(rule()), "Tell me when the line is down 30 min or more");
  assert.equal(ruleSentence(rule({ kind: "oee_below_target", unit: "percent", threshold: 65 })), "Tell me when a shift's OEE is below 65%");
  assert.equal(ruleSentence(rule({ kind: "review_waiting", unit: "hours", threshold: 8 })), "Tell me when a review has waited 8 h or more");
  assert.equal(ruleSentence(rule({ kind: "critical_spare_below_min", unit: "pieces", threshold: null })), "Tell me when a critical spare is below its minimum");
});

test("quiet hours label", () => {
  assert.equal(quietLabel({ quiet_start: "22:00", quiet_end: "06:00" }), "Quiet 22:00 to 06:00");
  assert.equal(quietLabel({ quiet_start: null, quiet_end: null }), "No quiet hours");
});

test("validation mirrors the server", () => {
  assert.equal(validateRule(toBody(rule())), null);
  assert.match(validateRule(toBody(rule({ threshold: null }))) ?? "", /threshold/);
  assert.equal(validateRule(toBody(rule({ threshold: null, enabled: false }))), null);
  assert.equal(validateRule(toBody(rule({ kind: "critical_spare_below_min", threshold: null }))), null);
  assert.match(validateRule(toBody(rule({ quiet_start: "22:00" }))) ?? "", /both/);
  assert.match(validateRule(toBody(rule({ quiet_start: "25:00", quiet_end: "06:00" }))) ?? "", /HH:MM/);
  assert.match(validateRule(toBody(rule({ escalate_after_minutes: 0 }))) ?? "", /Escalate/);
  assert.match(validateRule(toBody(rule({ daily_cap: 101 }))) ?? "", /cap/);
});

test("toBody drops display-only fields", () => {
  assert.deepEqual(Object.keys(toBody(rule())).sort(), ["channel", "daily_cap", "enabled", "escalate_after_minutes", "kind",
    "quiet_end", "quiet_start", "threshold", "utc_offset_minutes"]);
});

test("inbox: open before acknowledged, escalations first, then newest", () => {
  const items = [
    ev({ id: "old-open", created_at: "2026-12-08T10:00:00Z" }),
    ev({ id: "acked", created_at: "2026-12-08T15:00:00Z", acknowledged_at: "2026-12-08T15:01:00Z" }),
    ev({ id: "esc", escalated: true, created_at: "2026-12-08T09:00:00Z" }),
    ev({ id: "new-open", created_at: "2026-12-08T13:00:00Z" })];
  assert.deepEqual(sortInbox(items).map((i) => i.id), ["esc", "new-open", "old-open", "acked"]);
});

test("age labels", () => {
  const now = new Date("2026-12-08T14:00:00Z");
  assert.equal(ageLabel("2026-12-08T14:00:00Z", now), "just now");
  assert.equal(ageLabel("2026-12-08T13:44:00Z", now), "16 min ago");
  assert.equal(ageLabel("2026-12-08T11:00:00Z", now), "3 h ago");
  assert.equal(ageLabel("2026-12-05T14:00:00Z", now), "3 d ago");
});

test("push key decodes and only same-app links are followed", () => {
  assert.deepEqual([...urlBase64ToBytes("AQID")], [1, 2, 3]);
  assert.deepEqual([...urlBase64ToBytes("_-8")], [255, 239]);
  assert.equal(safeLink("/incidents/abc"), "/incidents/abc");
  assert.equal(safeLink("/lines/1/hub/changes/2"), "/lines/1/hub/changes/2");
  assert.equal(safeLink("https://evil.example/x"), "/me/alerts");
  assert.equal(safeLink("//evil.example"), "/me/alerts");
  assert.equal(safeLink("javascript:alert(1)"), "/me/alerts");
  assert.equal(safeLink(null), "/me/alerts");
});

test("push support needs worker, push manager and notifications", () => {
  assert.equal(pushSupport({ serviceWorker: {}, PushManager: {}, Notification: {} }), true);
  assert.equal(pushSupport({ serviceWorker: {}, Notification: {} }), false);
  assert.equal(typeof offsetFromBrowser(), "number");
});
