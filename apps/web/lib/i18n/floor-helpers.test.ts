import assert from "node:assert/strict";
import { test } from "node:test";
import { cacheAgeLabel } from "../../features/floor/logic";
import { translator } from "./index";

const now = new Date("2026-01-01T12:00:00Z");
const ago = (s: number) => new Date(now.getTime() - s * 1000).toISOString();

test("age labels: English unchanged by default, Spanish with a translator", () => {
  assert.equal(cacheAgeLabel(ago(10), now), "just now");
  assert.equal(cacheAgeLabel(ago(300), now), "5 min ago");
  const es = translator("es");
  assert.equal(cacheAgeLabel(ago(10), now, es), "ahora mismo");
  assert.equal(cacheAgeLabel(ago(300), now, es), "hace 5 min");
  assert.equal(cacheAgeLabel(ago(7200), now, es), "hace 2 h");
  assert.equal(cacheAgeLabel(ago(86400), now, es), "hace 1 día");
  assert.equal(cacheAgeLabel(ago(3 * 86400), now, es), "hace 3 días");
  assert.equal(cacheAgeLabel(ago(3 * 86400), now), "3 days ago");
});
