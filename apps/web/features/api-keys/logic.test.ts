import { test } from "node:test";
import assert from "node:assert/strict";
import { lastUsedLabel, sortKeys, validateKeyInput } from "./logic";
import { mockKeys, seedKeys } from "./mock-keys";

test("validation explains what is missing", () => {
  assert.match(validateKeyInput(" ", ["read"])!, /name/);
  assert.match(validateKeyInput("x", [])!, /scope/);
  assert.equal(validateKeyInput("collector", ["ingest:write"]), null);
});

test("last used label", () => {
  const now = Date.parse("2026-12-07T12:00:00Z");
  const k = seedKeys().keys[0];
  assert.equal(lastUsedLabel({ ...k, last_used_at: null }, now), "Never");
  assert.equal(lastUsedLabel({ ...k, last_used_at: "2026-12-07T11:30:00Z" }, now), "30 min ago");
  assert.equal(lastUsedLabel({ ...k, last_used_at: "2026-12-07T09:00:00Z" }, now), "3 h ago");
  assert.equal(lastUsedLabel({ ...k, last_used_at: "2026-12-04T12:00:00Z" }, now), "3 d ago");
});

test("mock: create returns the plaintext once, list never carries it; revoke sorts last", () => {
  const db = seedKeys();
  const r = mockKeys.create(db, { name: "Line 4 collector", scopes: ["jobs:read", "ingest:write", "jobs:read"] });
  assert.ok(r.key.startsWith(r.record.prefix));
  assert.deepEqual(r.record.scopes, ["ingest:write", "jobs:read"]);
  assert.ok(!JSON.stringify(mockKeys.list(db)).includes(r.key));
  assert.throws(() => mockKeys.create(db, { name: "x", scopes: ["admin"] }), /non-grantable/);
  mockKeys.revoke(db, r.record.id);
  const sorted = sortKeys(mockKeys.list(db));
  assert.equal(sorted[0].revoked_at, null);
  assert.ok(sorted.slice(-2).every((k) => k.revoked_at));
});
