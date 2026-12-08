import { test } from "node:test";
import assert from "node:assert/strict";
import { MOCK_BULLETIN } from "../troubleshoot/fixes-mock";
import {
  FILTERS, KIND_LABEL, alertHref, applyFilter, bulletinAlert, bulletinMatchId, countAlerts, filterQuery, isBulletinAlert,
  kindTone, mergeAlerts, splitIds, trustLabel,
} from "./logic";
import { mockOps, newMockDb, seedAlerts } from "./mock";

const NOW = new Date("2026-12-09T12:00:00Z");

test("a bulletin match becomes a service_bulletin alert that links to the bulletin and the machine", () => {
  const a = bulletinAlert(MOCK_BULLETIN);
  assert.equal(a.kind, "service_bulletin");
  assert.equal(a.id, "bulletin:bm-1");
  assert.equal(a.title, "Bulletin: firmware 2.1 fixes fault E415");
  assert.match(a.body, /Cap/);
  assert.match(a.body, /SB-21 spindle drive firmware/);
  assert.equal(a.source_url, "https://oem.example/bulletins/sb-21");
  assert.equal(a.source_note, "Published by Capco Machines");
  assert.equal(a.read, false);
  assert.equal(a.new_value, "advisory");
  assert.equal(KIND_LABEL.service_bulletin, "Service bulletin");
  // Open goes to the machine's troubleshoot page for the fault the bulletin fixes (the fixes panel shows it).
  assert.equal(alertHref(a), `/machines/${encodeURIComponent(MOCK_BULLETIN.machine_id)}/troubleshoot?fault=E415`);
  const t = trustLabel(a);
  assert.deepEqual(t, { label: "Published by Capco Machines", detail: "oem.example", tone: "info" });
  assert.equal(kindTone("service_bulletin"), "info");
  assert.equal(kindTone("risk_threshold"), "neutral");
  assert.equal(kindTone("spare_zero"), "danger");
});

test("acknowledged or dismissed bulletins read as read; imports and manual entries say so", () => {
  assert.equal(bulletinAlert({ ...MOCK_BULLETIN, status: "acknowledged" }).read, true);
  const imp = bulletinAlert({ ...MOCK_BULLETIN, bulletin: { ...MOCK_BULLETIN.bulletin, source: "import", url: null, fault_codes: [] } });
  assert.equal(imp.source_note, "Imported bulletin");
  assert.equal(trustLabel(imp).detail, "No link on file");
  assert.equal(alertHref(imp), `/machines/${encodeURIComponent(MOCK_BULLETIN.machine_id)}`);
  assert.equal(bulletinAlert({ ...MOCK_BULLETIN, bulletin: { ...MOCK_BULLETIN.bulletin, source: "manual" } }).source_note, "Added by your team");
});

test("ids: bulletin alerts are told apart and split from inbox alerts", () => {
  assert.equal(isBulletinAlert("bulletin:bm-1"), true);
  assert.equal(isBulletinAlert("0193b1a0-0000-7000-8000-000000000006"), false);
  assert.equal(bulletinMatchId("bulletin:bm-1"), "bm-1");
  assert.deepEqual(splitIds(["a", "bulletin:b1", "c"]), { inbox: ["a", "c"], bulletins: ["b1"] });
});

test("merge keeps newest first; filters and counts include bulletins; the API never gets the bulletin kind", () => {
  const merged = mergeAlerts(seedAlerts(NOW), [bulletinAlert({ ...MOCK_BULLETIN, created_at: "2026-12-09T11:00:00Z" })]);
  assert.equal(merged.length, 6);
  const times = merged.map((a) => a.created_at);
  assert.deepEqual([...times].sort().reverse(), times);
  assert.equal(merged[0].kind, "service_bulletin");
  assert.deepEqual(applyFilter(merged, "service_bulletin").map((a) => a.id), ["bulletin:bm-1"]);
  assert.equal(countAlerts(merged).bulletins, 1);
  assert.ok(FILTERS.some((f) => f.value === "service_bulletin"));
  assert.deepEqual(filterQuery("service_bulletin"), {});
});

test("mock inbox shows the demo bulletin and marks it read like any alert", () => {
  const db = newMockDb(NOW);
  const page = mockOps.list(db, "data", { kind: "service_bulletin" });
  assert.equal(page.items.length, 1);
  assert.equal(page.items[0].kind, "service_bulletin");
  assert.deepEqual(mockOps.markRead(db, ["bulletin:bm-1"]), { marked: 1, unread: 3 });
});
