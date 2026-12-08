import { test } from "node:test";
import assert from "node:assert/strict";
import { ApiError } from "../../lib/api/client";
import { mockOps, newMockDb, scenarioFrom, seedAlerts } from "./mock";

test("seed data is synthetic, newest first, and every lifecycle alert cites a source", () => {
  const a = seedAlerts(new Date("2026-12-09T12:00:00Z"));
  assert.deepEqual([...a].sort((x, y) => y.id.localeCompare(x.id)).map((x) => x.id), a.map((x) => x.id));
  for (const x of a.filter((x) => x.kind === "lifecycle_change")) assert.match(x.source_url ?? "", /^https:\/\/vendor\.example\//);
  for (const x of a.filter((x) => x.kind === "risk_threshold")) assert.match(x.body, /does not say whether a part is compatible or safe to install/);
});

test("scenarioFrom only accepts known states", () => {
  assert.equal(scenarioFrom("empty"), "empty");
  assert.equal(scenarioFrom("error"), "error");
  assert.equal(scenarioFrom("loading"), "loading");
  assert.equal(scenarioFrom("<script>"), "data");
  assert.equal(scenarioFrom(null), "data");
});

test("list filters, empty and error scenarios", () => {
  const db = newMockDb();
  assert.equal(mockOps.list(db, "data").items.length, 6);           // 5 inbox alerts + the demo bulletin
  assert.equal(mockOps.list(db, "data").unread_count, 4);
  assert.ok(mockOps.list(db, "data", { unread_only: true }).items.every((a) => !a.read));
  assert.ok(mockOps.list(db, "data", { kind: "spare_zero" }).items.every((a) => a.kind === "spare_zero"));
  assert.deepEqual(mockOps.list(db, "empty"), { items: [], next_cursor: null, unread_count: 0 });
  assert.throws(() => mockOps.list(db, "error"), (e: unknown) => e instanceof ApiError && e.requestId === "req-mock-7f3a");
});

test("mark read is idempotent and mark all clears the count", () => {
  const db = newMockDb();
  const id = db.alerts.find((a) => !a.read)!.id;
  assert.deepEqual(mockOps.markRead(db, [id]), { marked: 1, unread: 3 });
  assert.deepEqual(mockOps.markRead(db, [id]), { marked: 0, unread: 3 });
  assert.deepEqual(mockOps.markAll(db), { marked: 3, unread: 0 });
});

test("digest preference round trip", () => {
  const db = newMockDb();
  assert.equal(db.prefs.digest_opt_out, false);
  const p = mockOps.setPrefs(db, true, new Date("2026-12-09T12:00:00Z"));
  assert.deepEqual(p, { digest_opt_out: true, updated_at: "2026-12-09T12:00:00.000Z" });
});
