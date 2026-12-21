import assert from "node:assert/strict";
import { test } from "node:test";
import { EVENTS, examples, sortDeliveries, statusLabel, statusTone, validateWebhook } from "./logic";
import { groupOf, operations } from "./reference";
import { mockWebhooks, seedWebhooks } from "./mock-webhooks";
import type { Delivery } from "./types";

const d = (id: string, status: Delivery["status"], at: string, attempts = 1): Delivery => ({
  id, webhook_id: "w", event_id: "e", event_type: "stop.ended", status, attempts, next_attempt_at: null, last_status: null, last_error: null, created_at: at, delivered_at: null, log: [],
});

test("a webhook address must be https, valid, with at least one event", () => {
  assert.equal(validateWebhook("https://hooks.example.com/in", ["stop.ended"], ""), null);
  assert.match(validateWebhook("ftp://x", ["stop.ended"], "")!, /https/);
  assert.match(validateWebhook("http://example.com", ["stop.ended"], "")!, /https/);
  assert.equal(validateWebhook("http://localhost:9000/x", ["stop.ended"], "", true), null);
  assert.match(validateWebhook("https://", ["stop.ended"], "")!, /valid/);
  assert.match(validateWebhook("https://a.example.com", [], "")!, /event/);
  assert.match(validateWebhook("https://a.example.com", ["stop.ended"], "x".repeat(301))!, /too long/);
});

test("the six events the API sends are all offered", () => {
  assert.deepEqual(EVENTS.map((e) => e.type), ["stop.started", "stop.ended", "oee.shift_closed", "alert.raised", "work_order.changed", "handover.signed"]);
});

test("delivery labels say what happened and what is next", () => {
  assert.equal(statusLabel(d("1", "delivered", "x")), "Delivered");
  assert.equal(statusLabel(d("1", "delivered", "x", 3)), "Delivered (attempt 3)");
  assert.equal(statusLabel(d("1", "pending", "x", 0)), "Waiting to send");
  assert.equal(statusLabel(d("1", "pending", "x", 2)), "Retrying (attempt 2 failed)");
  assert.equal(statusLabel(d("1", "failed", "x", 6)), "Failed after 6 tries");
  assert.deepEqual(["delivered", "pending", "failed"].map((s) => statusTone({ status: s as Delivery["status"] })), ["success", "info", "danger"]);
});

test("failed deliveries come first, then newest first", () => {
  const out = sortDeliveries([d("old", "delivered", "2026-01-01"), d("new", "delivered", "2026-01-03"), d("bad", "failed", "2026-01-02")]);
  assert.deepEqual(out.map((x) => x.id), ["bad", "new", "old"]);
});

test("examples carry the base address and never a real secret", () => {
  const ex = examples("https://api.acme.test");
  assert.ok(ex.length >= 5 && ex.every((e) => e.code.length > 40));
  assert.ok(ex.some((e) => e.code.includes("https://api.acme.test/v1/stops")));
  assert.ok(ex.every((e) => !/whsec_[a-z0-9]{10}/i.test(e.code)));
});

test("the reference lists every operation, grouped, with its parameters", () => {
  const ops = operations({ paths: {
    "/v1/webhooks": { get: { summary: "List" }, post: { summary: "Subscribe", requestBody: {} } },
    "/v1/stops": { get: { summary: "Stops", parameters: [{ in: "query", name: "limit", schema: { type: "integer" } }, { in: "query", name: "from", required: true, schema: { type: "string" } }] } },
    "/v1/assets/bulk": { post: { summary: "Bulk" } },
  } });
  assert.deepEqual(ops.map((o) => `${o.method} ${o.path}`), ["GET /v1/stops", "POST /v1/assets/bulk", "GET /v1/webhooks", "POST /v1/webhooks"]);
  assert.equal(ops[0].params.length, 2);
  assert.ok(ops[0].params.find((p) => p.name === "from")!.required);
  assert.equal(ops[3].hasBody, true);
  assert.equal(groupOf("/v1/webhooks/dispatch"), "Webhooks");
});

test("the offline mock keeps the secret to the create response and refuses bad input", () => {
  const db = seedWebhooks();
  const made = mockWebhooks.create(db, { url: "https://x.example.com/in", events: ["stop.ended", "stop.ended"], description: " bi " });
  assert.match(made.secret, /^whsec_/);
  assert.deepEqual(made.webhook.events, ["stop.ended"]);
  assert.ok(!JSON.stringify(mockWebhooks.list(db)).includes(made.secret));
  assert.throws(() => mockWebhooks.create(db, { url: "https://x.example.com", events: ["nope"], description: "" }), /unknown event/);
  assert.equal(mockWebhooks.setActive(db, made.webhook.id, false).active, false);
  const failed = db.deliveries.find((x) => x.status === "failed")!;
  assert.equal(mockWebhooks.replay(db, failed.id).status, "delivered");
  mockWebhooks.remove(db, made.webhook.id);
  assert.throws(() => mockWebhooks.remove(db, made.webhook.id), /Not found/);
});
