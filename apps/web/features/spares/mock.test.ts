import { test } from "node:test";
import assert from "node:assert/strict";
import { ApiError } from "../../lib/api/client";
import { MOCK_PLANTS, mockOps, scenarioFrom, seedRecommendations } from "./mock";

const RANK = { critical: 0, high: 1, medium: 2, low: 3, covered: 4 } as const;

test("mock data is sorted like the API: band, then points, then shortfall", () => {
  const { items } = seedRecommendations();
  for (let i = 1; i < items.length; i++) {
    const a = items[i - 1], b = items[i];
    const key = (r: typeof a) => [RANK[r.priority], -r.priority_points, -r.shortfall];
    const [ka, kb] = [key(a), key(b)];
    const cmp = ka[0] - kb[0] || ka[1] - kb[1] || ka[2] - kb[2];
    assert.ok(cmp <= 0, `${a.catalog_number} before ${b.catalog_number}`);
  }
});

test("mock totals add up and shortfall = max(0, target - on shelf)", () => {
  const d = seedRecommendations();
  assert.equal(d.totals.lines, d.items.length);
  assert.equal(d.totals.shortfall, d.items.reduce((n, r) => n + r.shortfall, 0));
  for (const r of d.items) {
    assert.equal(r.shortfall, Math.max(0, r.target_qty - r.on_shelf));
    assert.equal(r.priority === "covered", r.shortfall === 0);
  }
  assert.deepEqual(d.totals.by_priority, { critical: 2, high: 1, medium: 3, low: 1, covered: 2 });
});

test("scenarios: empty plant, error with request id, unknown plant", () => {
  assert.equal(scenarioFrom("empty"), "empty");
  assert.equal(scenarioFrom("nope"), "data");
  assert.equal(mockOps.recommendations(MOCK_PLANTS[1].id, "data").items.length, 0);
  assert.equal(mockOps.recommendations(MOCK_PLANTS[0].id, "empty").items.length, 0);
  assert.throws(() => mockOps.recommendations(MOCK_PLANTS[0].id, "error"),
    (e: unknown) => e instanceof ApiError && e.requestId === "req-mock-spares-503");
  assert.throws(() => mockOps.recommendations("nope", "data"), (e: unknown) => e instanceof ApiError && e.status === 404);
});
