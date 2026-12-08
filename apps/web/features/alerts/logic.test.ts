import { test } from "node:test";
import assert from "node:assert/strict";
import {
  alertHref, applyFilter, badgeText, countAlerts, dayLabel, digestSummary, filterQuery, groupByDay, hostOf,
  lifecycleValue, markLocally, trustLabel,
} from "./logic";
import { seedAlerts } from "./mock";

const NOW = new Date("2026-12-09T12:00:00Z");
const alerts = seedAlerts(NOW);

test("filterQuery maps the filter to the API query", () => {
  assert.deepEqual(filterQuery("all"), {});
  assert.deepEqual(filterQuery("unread"), { unread_only: true });
  assert.deepEqual(filterQuery("spare_zero"), { kind: "spare_zero" });
});

test("applyFilter keeps the order and filters locally", () => {
  assert.equal(applyFilter(alerts, "all").length, 5);
  assert.ok(applyFilter(alerts, "unread").every((a) => !a.read));
  assert.deepEqual(applyFilter(alerts, "lifecycle_change").map((a) => a.kind), ["lifecycle_change", "lifecycle_change"]);
});

test("trustLabel: confirmed record with source host, rule verdict with weights, storeroom import", () => {
  const [lc, risk, spare] = alerts;
  assert.deepEqual(trustLabel(lc), { label: "Confirmed record", detail: "vendor.example", tone: "info" });
  assert.deepEqual(trustLabel(risk), { label: "Rule verdict", detail: "Risk weights risk-1.0.0", tone: "neutral" });
  assert.equal(trustLabel(spare).label, "Storeroom import");
  assert.equal(trustLabel({ kind: "lifecycle_change", source_url: null, source_note: null }).detail, "Source missing");
  for (const a of alerts) assert.doesNotMatch(trustLabel(a).label, /AI|compatible|safe/i);
});

test("hostOf tolerates bad URLs", () => {
  assert.equal(hostOf("https://www.example.com/x"), "example.com");
  assert.equal(hostOf("not a url"), "not a url");
});

test("alertHref prefers the device, then the machine, else none", () => {
  assert.equal(alertHref({ device_id: "d 1", machine_id: "m" }), "/devices/d%201");
  assert.equal(alertHref({ device_id: null, machine_id: "m" }), "/machines/m");
  assert.equal(alertHref({ device_id: null, machine_id: null }), null);
});

test("lifecycleValue only passes known statuses", () => {
  assert.equal(lifecycleValue("discontinued"), "discontinued");
  assert.equal(lifecycleValue("46"), null);
  assert.equal(lifecycleValue(null), null);
});

test("countAlerts uses the server unread count when given", () => {
  assert.deepEqual(countAlerts(alerts), { unread: 3, lifecycle: 2, spares: 2, risk: 1, bulletins: 0 });
  assert.equal(countAlerts(alerts, 40).unread, 40);
});

test("dayLabel and groupByDay group newest-first alerts by UTC day", () => {
  assert.equal(dayLabel("2026-12-09T01:00:00Z", NOW), "Today");
  assert.equal(dayLabel("2026-12-08T23:00:00Z", NOW), "Yesterday");
  assert.equal(dayLabel("2026-12-06T10:00:00Z", NOW), "6 Dec 2026");
  const groups = groupByDay(alerts, NOW);
  assert.deepEqual(groups.map((g) => [g.day, g.items.length]), [["Today", 3], ["Yesterday", 1], ["6 Dec 2026", 1]]);
});

test("markLocally marks some or all without mutating", () => {
  const one = markLocally(alerts, [alerts[0].id]);
  assert.equal(one[0].read, true);
  assert.equal(alerts[0].read, false);
  assert.ok(markLocally(alerts, "all").every((a) => a.read));
});

test("badgeText hides zero and caps at 99+", () => {
  assert.equal(badgeText(0), null);
  assert.equal(badgeText(7), "7");
  assert.equal(badgeText(120), "99+");
});

test("digestSummary says what happens in plain words", () => {
  assert.match(digestSummary(true), /not get the weekly email/);
  assert.match(digestSummary(false), /Once a week/);
});
