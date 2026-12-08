import { test } from "node:test";
import assert from "node:assert/strict";
import { agoLabel, connectBody, countRows, emptyForm, isConnected, linkBadge, safeUrl, shortRev, sortForReview, statusBadge, validateConnect } from "./logic";
import { MOCK_ITEM_ID, MOCK_VERSION_ID, mockPartners, seedPartners } from "./mock-partners";

test("connect form validation follows the API rules", () => {
  const f = emptyForm();
  assert.match(validateConnect("copia", "paste", f)!, /organization/);
  assert.match(validateConnect("copia", "paste", { ...f, org: "acme" })!, /token/);
  assert.equal(validateConnect("copia", "paste", { ...f, org: "acme", token: "t" }), null);
  assert.match(validateConnect("copia", "paste", { ...f, org: "a/b", token: "t" })!, /organization/);
  assert.match(validateConnect("copia", "paste", { ...f, org: "acme", token: "t", baseUrl: "http://10.0.0.1:80" })!, /address/);
  assert.match(validateConnect("sparetech", "paste", { ...f, token: "nocolon" })!, /client_id:client_secret/);
  assert.equal(validateConnect("sparetech", "paste", { ...f, token: "id:secret" }), null);
  assert.match(validateConnect("sparetech", "env", { ...f, secretEnv: "CMMS_X" })!, /PARTNER_/);
  assert.equal(validateConnect("sparetech", "env", { ...f, secretEnv: "PARTNER_SPARETECH_ACME" }), null);
});

test("connect body carries only the chosen secret source and the partner's settings", () => {
  assert.deepEqual(connectBody("copia", "env", { ...emptyForm(), token: "leftover", secretEnv: " PARTNER_C ", org: " acme " }),
    { partner: "copia", secret_env: "PARTNER_C", org: "acme" });
  assert.deepEqual(connectBody("sparetech", "paste", { ...emptyForm(), token: " id:s ", environment: "sandbox", lifecycleField: "LIFECYCLE", plants: "1000, 2000" }),
    { partner: "sparetech", api_key: "id:s", environment: "sandbox", field_map: { lifecycle: "LIFECYCLE" }, plants: ["1000", "2000"] });
});

test("badges, counts, ordering and display helpers", () => {
  assert.equal(statusBadge("error").tone, "danger");
  assert.equal(linkBadge("needs_review").label, "Conflict · needs review");
  assert.equal(linkBadge("proposed").label, "Rule proposal · needs review");
  assert.deepEqual(countRows("copia", {}), []);
  assert.deepEqual(countRows("copia", { objects: 3, revisions: 2, versions: 1, changes: 1, proposed: 1, no_program: 1 }).map((r) => r.value), [3, 2, 1, 1]);
  assert.deepEqual(countRows("sparetech", { records: 9, linked: 4, needs_review: 2, skipped: 1 }).map((r) => r.value), [9, 4, 2, 1]);
  const db = seedPartners();
  assert.deepEqual(sortForReview(db.links).map((l) => l.status).slice(0, 3), ["needs_review", "proposed", "proposed"]);
  assert.equal(shortRev("3f2a9c1e5b7d4a6f8e0c"), "3f2a9c1e5b7d");
  assert.equal(shortRev("run:9001"), "run:9001");
  assert.equal(safeUrl("javascript:alert(1)"), null);
  assert.equal(safeUrl("https://app.copia.io/x"), "https://app.copia.io/x");
  assert.equal(agoLabel("2026-12-08T11:00:00Z", Date.parse("2026-12-08T12:00:00Z")), "1 h ago");
});

test("mock follows the API: no token returned, vault needed to paste, review decisions stick", () => {
  const db = seedPartners(Date.parse("2026-12-08T12:00:00Z"));
  const c = mockPartners.connect(db, { partner: "copia", api_key: "copia-token-123", org: "acme" });
  assert.ok(!JSON.stringify(mockPartners.page(db)).includes("copia-token-123"));
  assert.equal(c.scope.base_url, "https://app.copia.io");
  db.vault = false;
  assert.throws(() => mockPartners.connect(db, { partner: "sparetech", api_key: "id:s" }), /Vault/);
  const st = mockPartners.connect(db, { partner: "sparetech", secret_env: "PARTNER_ST" });
  assert.equal(st.secret_source, "env");
  const review = mockPartners.links(db, c.id, true).items;
  assert.equal(review.length, 2);
  assert.throws(() => mockPartners.confirm(db, "l3"), /pick the machine/);
  assert.equal(mockPartners.confirm(db, "l3", "m-palletizer").status, "confirmed");
  assert.equal(mockPartners.reject(db, "l1").status, "rejected");
  assert.equal(mockPartners.links(db, c.id, true).items.length, 1);
  assert.equal(mockPartners.versionInCopia(db, MOCK_VERSION_ID).author, "Dana Ortiz");
  assert.throws(() => mockPartners.versionInCopia(db, "nope"), /did not come from Copia/);
  assert.equal(mockPartners.facts(db, MOCK_ITEM_ID)[0].source, "SPARETECH");
  const off = mockPartners.disconnect(db, c.id);
  assert.ok(!isConnected(off));
  assert.throws(() => mockPartners.sync(db, c.id), /disconnected/);
});
