import { test } from "node:test";
import assert from "node:assert/strict";
import { apiKeysTranslator } from "../../lib/i18n/apikeys-catalog";
import { isCollectorKey, lastUsedLabel, linesLabel, proposedLines, sortKeys, validateKeyInput } from "./logic";
import { mockKeys, seedKeys } from "./mock-keys";

test("validation explains what is missing", () => {
  assert.match(validateKeyInput(" ", ["read"])!, /name/);
  assert.match(validateKeyInput("x", [])!, /scope/);
  assert.equal(validateKeyInput("collector", ["ingest:write"], ["line-a1"]), null);
  assert.match(validateKeyInput("collector", ["ingest:write"])!, /line_needed/);
  assert.equal(validateKeyInput("script", ["ingest:write", "plant:read"]), null);
});

const t = apiKeysTranslator("en");

test("last used label", () => {
  const now = Date.parse("2026-12-07T12:00:00Z");
  const k = seedKeys().keys[0];
  assert.equal(lastUsedLabel({ ...k, last_used_at: null }, t, now), "Never");
  assert.equal(lastUsedLabel({ ...k, last_used_at: "2026-12-07T11:30:00Z" }, t, now), "30 min ago");
  assert.equal(lastUsedLabel({ ...k, last_used_at: "2026-12-07T09:00:00Z" }, t, now), "3 h ago");
  assert.equal(lastUsedLabel({ ...k, last_used_at: "2026-12-04T12:00:00Z" }, apiKeysTranslator("es"), now), apiKeysTranslator("es")("apikeys.d_ago", { n: 3 }));
});

test("the lines of a key, and what tying proposes", () => {
  const [old, tied, script] = seedKeys().keys;
  const names = new Map([["line-a2", "Akron · Packaging"]]);
  assert.equal(linesLabel(old, names, t), "Opens every line");
  assert.equal(linesLabel(tied, names, t), "Akron · Packaging");
  assert.equal(linesLabel(script, names, t), null);
  assert.deepEqual(proposedLines(old), ["line-a1", "line-a3"]);
  assert.deepEqual(proposedLines(tied), ["line-a2"]);
  assert.ok(isCollectorKey(["jobs:read"]) && !isCollectorKey([]) && !isCollectorKey(["read"]));
});

test("mock: a collector key names its lines, and tying ends every line", () => {
  const db = seedKeys();
  assert.throws(() => mockKeys.create(db, { name: "x", scopes: ["ingest:write"] }), /line/);
  mockKeys.setLines(db, db.keys[0].id, ["line-a1"]);
  assert.equal(db.keys[0].opens_every_line, false);
  assert.deepEqual(db.keys[0].line_ids, ["line-a1"]);
});

test("mock: create returns the plaintext once, list never carries it; revoke sorts last", () => {
  const db = seedKeys();
  const r = mockKeys.create(db, { name: "Line 4 collector", scopes: ["jobs:read", "ingest:write", "jobs:read"], line_ids: ["line-a1"] });
  assert.ok(r.key.startsWith(r.record.prefix));
  assert.deepEqual(r.record.scopes, ["ingest:write", "jobs:read"]);
  assert.ok(!JSON.stringify(mockKeys.list(db)).includes(r.key));
  assert.throws(() => mockKeys.create(db, { name: "x", scopes: ["admin"] }), /non-grantable/);
  mockKeys.revoke(db, r.record.id);
  const sorted = sortKeys(mockKeys.list(db));
  assert.equal(sorted[0].revoked_at, null);
  assert.ok(sorted.slice(-2).every((k) => k.revoked_at));
});
