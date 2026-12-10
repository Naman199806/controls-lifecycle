import { test } from "node:test";
import assert from "node:assert/strict";
import { agoLabel, connectBody, countRows, isConnected, REASON_TEXT, statusBadge, suggestEnvName, testBody, validateConnect, validateOrganizationId } from "./logic";
import { FILE_GUIDES, FILE_VENDORS, guideFor, LIVE_GUIDES, LIVE_VENDORS } from "./vendors";
import type { IntegrationTestReason } from "./types";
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

// ---- brief 146: setup screens, test connection ---------------------------------------------


test("every vendor has a guide with steps and a vendor docs link", () => {
  assert.deepEqual(LIVE_VENDORS, ["maintainx", "fiix"]);
  assert.deepEqual(FILE_VENDORS, ["maximo", "sap_pm", "upkeep", "limble", "emaint"]);
  for (const v of LIVE_VENDORS) {
    const g = LIVE_GUIDES[v];
    assert.ok(g.steps.length >= 4 && g.docs.every((d) => d.url.startsWith("https://")), v);
    assert.match(g.readOnlyNote, /GET|FindRequest/);
  }
  for (const v of FILE_VENDORS) {
    const g = FILE_GUIDES[v];
    assert.equal(g.exports.length, 2, v);
    assert.ok(g.docs.every((d) => d.url.startsWith("https://")), v);
  }
  assert.equal(guideFor("maintainx")?.mode, "live");
  assert.equal(guideFor("limble")?.mode, "file");
  assert.equal(guideFor("maximo2"), null);
  assert.equal(guideFor(null), null);
  assert.match(LIVE_GUIDES.maintainx.steps.join(" "), /Settings.*Integrations.*API Keys.*New Key/);
  assert.match(LIVE_GUIDES.fiix.steps.join(" "), /Connect Management.*MA Connect API Application Settings/);
});

test("organization id is optional, numeric and MaintainX only", () => {
  assert.equal(validateOrganizationId("maintainx", ""), null);
  assert.equal(validateOrganizationId("maintainx", " 4242 "), null);
  assert.match(validateOrganizationId("maintainx", "acme")!, /number/);
  assert.match(validateOrganizationId("fiix", "1")!, /MaintainX/);
  assert.match(validateConnect("maintainx", "paste", { ...empty, apiKey: "k", organizationId: "x" })!, /number/);
  assert.deepEqual(testBody("maintainx", "paste", { ...empty, apiKey: " k ", organizationId: "77" }),
    { kind: "maintainx", api_key: "k", organization_id: "77" });
  assert.deepEqual(testBody("fiix", "env", { ...empty, secretEnv: "CMMS_F", baseUrl: "acme.macmms.com", organizationId: "77" }),
    { kind: "fiix", secret_env: "CMMS_F", base_url: "acme.macmms.com" });
});

test("every failure reason has a title and a fix per vendor", () => {
  const reasons: IntegrationTestReason[] = ["wrong_key", "no_permission", "rate_limited", "wrong_address", "needs_organization", "unavailable", "unexpected_response", "refused", "too_large"];
  for (const r of reasons) {
    assert.ok(REASON_TEXT[r].title && REASON_TEXT[r].fix.maintainx && REASON_TEXT[r].fix.fiix, r);
  }
});

test("offline test connection: counts and field names, failures by reason, never the key", () => {
  const db = seedIntegrations(Date.parse("2026-12-10T12:00:00Z"));
  const ok = mockIntegrations.test(db, { kind: "maintainx", api_key: "trial-key-123" });
  assert.ok(ok.ok && ok.mapping_ok && ok.resources.some((r) => r.resource === "assets" && r.fields.includes("manufacturer")));
  assert.ok(!JSON.stringify(ok).includes("trial-key-123"));
  const wrong = mockIntegrations.test(db, { kind: "maintainx", api_key: "wrong-key" });
  assert.equal(wrong.reason, "wrong_key");
  assert.equal(wrong.status, 401);
  assert.match(wrong.message!, /API Keys/);
  assert.equal(mockIntegrations.test(db, { kind: "fiix", api_key: "a:b:c", base_url: "https://evil.example.com" }).reason, "wrong_address");
  assert.equal(mockIntegrations.test(db, { kind: "fiix", api_key: "one", base_url: "acme.macmms.com" }).reason, "wrong_key");
  assert.ok(mockIntegrations.test(db, { integration_id: db.items[0].id }).ok);
  assert.throws(() => mockIntegrations.test(db, { kind: "maintainx" }), /one of/);
});
