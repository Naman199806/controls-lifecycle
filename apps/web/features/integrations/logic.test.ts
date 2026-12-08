import { test } from "node:test";
import assert from "node:assert/strict";
import { agoLabel, connectBody, countRows, isConnected, statusBadge, suggestEnvName, validateConnect } from "./logic";
import { mockIntegrations, seedIntegrations } from "./mock-integrations";

const empty = { apiKey: "", secretEnv: "", baseUrl: "" };

test("connect form validation", () => {
  assert.match(validateConnect("maintainx", "paste", empty)!, /Paste/);
  assert.equal(validateConnect("maintainx", "paste", { ...empty, apiKey: "k" }), null);
  assert.match(validateConnect("maintainx", "env", { ...empty, secretEnv: "DATABASE_URL" })!, /CMMS_/);
  assert.equal(validateConnect("maintainx", "env", { ...empty, secretEnv: "CMMS_MX_ACME" }), null);
  assert.match(validateConnect("fiix", "paste", { ...empty, apiKey: "a:b:c" })!, /Fiix address/);
  assert.match(validateConnect("fiix", "paste", { ...empty, apiKey: "a:b:c", baseUrl: "https://evil.example.com" })!, /macmms/);
  assert.match(validateConnect("fiix", "paste", { ...empty, apiKey: "onlyone", baseUrl: "acme.macmms.com" })!, /appKey/);
  assert.equal(validateConnect("fiix", "paste", { ...empty, apiKey: "a:b:c", baseUrl: "https://acme.macmms.com" }), null);
});

test("connect body carries only the chosen key source", () => {
  assert.deepEqual(connectBody("maintainx", "env", { apiKey: "leftover", secretEnv: " CMMS_X ", baseUrl: "x" }),
    { kind: "maintainx", secret_env: "CMMS_X" });
  assert.deepEqual(connectBody("fiix", "paste", { apiKey: " a:b:c ", secretEnv: "", baseUrl: "acme.macmms.com" }),
    { kind: "fiix", api_key: "a:b:c", base_url: "acme.macmms.com" });
});

test("status badges and labels", () => {
  assert.equal(statusBadge("ok").tone, "success");
  assert.equal(statusBadge("error").label, "Sync failed");
  const now = Date.parse("2026-12-07T12:00:00Z");
  assert.equal(agoLabel(null, now), "Never");
  assert.equal(agoLabel("2026-12-07T11:48:00Z", now), "12 min ago");
  assert.equal(agoLabel("2026-12-05T12:00:00Z", now), "2 d ago");
  assert.equal(suggestEnvName("maintainx", "Acme Foods, Inc."), "CMMS_MAINTAINX_ACME_FOODS_INC");
});

test("count rows summarise the last sync", () => {
  assert.deepEqual(countRows({}), []);
  const rows = countRows({ assets_read: 10, machines_created: 2, machines_updated: 8, needs_review: 1, work_orders_imported: 5,
    work_orders_matched: 4, assets_rejected: 1, work_orders_rejected: 2 });
  assert.deepEqual(rows.map((r) => [r.label, r.value]), [["Assets read", 10], ["Need review", 1], ["Work orders", 5], ["Skipped records", 3]]);
});

test("mock follows the API rules: no key returned, vault needed for pasted keys, disconnect keeps nothing", () => {
  const db = seedIntegrations(Date.parse("2026-12-07T12:00:00Z"));
  const fiix = mockIntegrations.connect(db, { kind: "fiix", api_key: "a:b:c", base_url: "Acme.macmms.com/api/" });
  assert.equal(fiix.base_url, "https://acme.macmms.com");
  assert.ok(!JSON.stringify(mockIntegrations.page(db)).includes("a:b:c"));
  db.vault = false;
  assert.throws(() => mockIntegrations.connect(db, { kind: "maintainx", api_key: "k" }), /Vault/);
  const mx = mockIntegrations.connect(db, { kind: "maintainx", secret_env: "CMMS_MX" });
  assert.equal(mx.secret_source, "env");
  assert.equal(mockIntegrations.sync(db, mx.id).state, "succeeded");
  assert.ok(isConnected(mockIntegrations.page(db).items.find((i) => i.id === mx.id)));
  const off = mockIntegrations.disconnect(db, mx.id);
  assert.equal(off.secret_source, null);
  assert.throws(() => mockIntegrations.sync(db, mx.id), /disconnected/);
});
