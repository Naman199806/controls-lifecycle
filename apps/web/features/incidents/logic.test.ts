import { test } from "node:test";
import assert from "node:assert/strict";
import {
  QUICK_ACTIONS, buildEvent, citeLabels, closeBlockers, eventDetail, filterEvents, formatDuration, isBackdated,
  liveDowntime, newIncidentHref, nextStatuses, parseOpenFrom, partStatusText, sortIncidents, statusVerb,
} from "./logic";
import type { ActionItem, IncidentEvent } from "./types";

const q = (key: string) => QUICK_ACTIONS.find((x) => x.key === key)!;
const NOW = Date.parse("2026-12-08T10:00:00Z");

test("one-tap buttons map to event kinds and results", () => {
  assert.deepEqual(QUICK_ACTIONS.map((x) => x.label).slice(0, 8),
    ["Checked", "Tried", "Worked", "Didn't work", "Part used", "Measurement", "Photo", "Hand over"]);
  const r = buildEvent(q("didnt"), { text: " Reset clutch ", authorName: "Ana" }, NOW);
  assert.ok("event" in r);
  assert.deepEqual(r.event, { kind: "action", text: "Reset clutch", author_name: "Ana", result: "did_not_work" });
  assert.ok("error" in buildEvent(q("checked"), { text: "  " }, NOW));
});

test("part, measurement and handover need their fields", () => {
  assert.ok("error" in buildEvent(q("part"), {}, NOW));
  assert.ok("error" in buildEvent(q("part"), { catalog: "1756-IF16", qty: "0" }, NOW));
  const p = buildEvent(q("part"), { catalog: "1756-IF16" }, NOW);
  assert.ok("event" in p && p.event.data?.qty === 1);
  const m = buildEvent(q("measure"), { text: "Air", value: "4,2", unit: "bar" }, NOW);
  assert.ok("event" in m);
  assert.deepEqual(m.event.data, { value: 4.2, unit: "bar" });
  assert.ok("error" in buildEvent(q("measure"), { value: "high" }, NOW));
  assert.ok("error" in buildEvent(q("handover"), { text: "Next: cam", from: "Ana" }, NOW));
  const h = buildEvent(q("handover"), { text: "Next: cam", from: "Ana", to: "Raj" }, NOW);
  assert.ok("event" in h && h.event.data?.to === "Raj");
});

test("backdating needs a reason; a near-now time is server time; the future is refused", () => {
  const early = new Date(NOW - 30 * 60_000);
  const local = (d: Date) => new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
  assert.ok("error" in buildEvent(q("note"), { text: "Smoke", when: local(early) }, NOW));
  const ok = buildEvent(q("note"), { text: "Smoke", when: local(early), backdateReason: "Told at shift start" }, NOW);
  assert.ok("event" in ok && ok.event.ts && ok.event.backdate_reason === "Told at shift start");
  const near = buildEvent(q("note"), { text: "Smoke", when: local(new Date(NOW - 30_000)) }, NOW);
  assert.ok("event" in near && near.event.ts === undefined);
  assert.ok("error" in buildEvent(q("note"), { text: "x", when: local(new Date(NOW + 3_600_000)) }, NOW));
  assert.equal(isBackdated(new Date(NOW - 60_000).toISOString(), NOW), false);
});

test("durations read in plain words", () => {
  assert.equal(formatDuration(35), "35 s");
  assert.equal(formatDuration(240), "4 min");
  assert.equal(formatDuration(3900), "1 h 05 min");
  assert.equal(formatDuration(2 * 86400 + 3 * 3600), "2 d 3 h");
  assert.equal(formatDuration(null), "—");
  const view = { downtime_seconds: 600, as_of: new Date(NOW).toISOString(), status: "open" as const };
  assert.equal(liveDowntime(view, NOW + 30_000), 630);
  assert.equal(liveDowntime({ ...view, status: "resolved" }, NOW + 30_000), 600);
});

const ev = (id: string, ts: string, kind: IncidentEvent["kind"] = "note") => ({ id, ts, kind });

test("cite labels match the AI's time-ordered E-numbers; filters by type", () => {
  const evs = [ev("b", "2026-12-08T06:10:00Z", "action"), ev("a", "2026-12-08T06:00:00Z", "status_change"),
    ev("c", "2026-12-08T06:10:00Z", "part_used")];
  assert.deepEqual([...citeLabels(evs)], [["a", "E1"], ["b", "E2"], ["c", "E3"]]);
  assert.deepEqual(filterEvents(evs, "tries").map((e) => e.id), ["b"]);
  assert.equal(filterEvents(evs, "all").length, 3);
});

const action = (x: Partial<ActionItem>): ActionItem => ({
  id: "a", incident_id: "i", incident_title: "t", incident_href: "/incidents/i", machine_id: null,
  kind: "containment", title: "Check caps", owner_id: null, due_on: null, status: "open", source_event_id: null,
  deferred_reason: null, work_order_id: null, work_order_external_id: null, created_at: "", done_at: null, ...x,
});

test("close needs containment done, cancelled or deferred; status buttons follow the rules", () => {
  assert.equal(closeBlockers([action({}), action({ id: "b", status: "done" }), action({ id: "c", deferred_reason: "On order" }),
    action({ id: "d", kind: "preventive" })]).length, 1);
  assert.deepEqual(nextStatuses("open"), ["monitoring", "resolved"]);
  assert.deepEqual(nextStatuses("closed"), []);
  assert.equal(statusVerb("open", "resolved"), "Reopen");
  assert.equal(statusVerb("resolved", "open"), "Resolve");
});

test("open-fast links round-trip; sorting puts open and severe first", () => {
  const href = newIncidentHref({ machineId: "m1", code: "F-231", source: "live" });
  assert.equal(href, "/incidents/new?machine=m1&code=F-231&source=live");
  const back = parseOpenFrom((k) => new URLSearchParams(href.split("?")[1]).get(k));
  assert.deepEqual(back, { machineId: "m1", code: "F-231", source: "live", downtimeEventId: null });
  assert.equal(parseOpenFrom(() => null).source, null);
  assert.equal(newIncidentHref(), "/incidents/new");
  const xs = sortIncidents([
    { status: "resolved" as const, severity: 1, started_at: "2026-12-08T09:00:00Z" },
    { status: "open" as const, severity: 2, started_at: "2026-12-08T08:00:00Z" },
    { status: "open" as const, severity: 1, started_at: "2026-12-07T08:00:00Z" },
  ]);
  assert.deepEqual(xs.map((x) => `${x.status}${x.severity}`), ["open1", "open2", "resolved1"]);
});

test("event details and part status read plainly", () => {
  assert.equal(eventDetail({ kind: "measurement", data: { value: 4.2, unit: "bar" } }), "4.2 bar");
  assert.equal(eventDetail({ kind: "part_used", data: { catalog: "1756-IF16", series: "B", qty: 2 } }), "1756-IF16/B × 2");
  assert.equal(eventDetail({ kind: "handover", data: { from: "Ana", to: "Raj" } }), "Ana → Raj");
  assert.equal(eventDetail({ kind: "note", data: {} }), null);
  assert.equal(partStatusText({ lifecycle_status: "end_of_life", on_shelf: 0 }), "end of life · none on the shelf");
});
