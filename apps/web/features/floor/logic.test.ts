import { test } from "node:test";
import assert from "node:assert/strict";
import { cacheAgeLabel, makeLog, minutesBetween, pruneCache, tokenFromScan, type CacheEntry } from "./logic";

const NOW = new Date("2026-12-08T09:30:00Z");

test("tokenFromScan takes the token from a label URL or a typed code, and nothing else", () => {
  const tok = "AbCdEfGhIjKlMnOpQrStUv";
  assert.equal(tokenFromScan(`https://app.example.com/floor/t/${tok}`), tok);
  assert.equal(tokenFromScan(`https://app.example.com/floor/t/${tok}?x=1`), tok);
  assert.equal(tokenFromScan(`  ${tok} `), tok);
  assert.equal(tokenFromScan("https://evil.example.com/login"), null);
  assert.equal(tokenFromScan("short"), null);
  assert.equal(tokenFromScan(""), null);
});

test("makeLog trims, drops empty parts and needs some content", () => {
  const log = makeLog({ machineId: "m1", note: "  Swapped the seal ", parts: [{ catalog_number: " 1734-IB8 ", quantity: 1 }, { catalog_number: "", quantity: 2 }] }, NOW);
  assert.equal(log.note, "Swapped the seal");
  assert.deepEqual(log.parts_used, [{ catalog_number: "1734-IB8", quantity: 1 }]);
  assert.equal(log.logged_at, NOW.toISOString());
  assert.match(log.client_id, /^[0-9a-f-]{36}$/);
  assert.throws(() => makeLog({ machineId: "m1", note: "   " }, NOW), /Add a note/);
  const timed = makeLog({ machineId: "m1", startedAt: "2026-12-08T09:00:00Z" }, NOW);
  assert.equal(timed.minutes, 30);
  assert.equal(timed.started_at, "2026-12-08T09:00:00Z");
  const photo = makeLog({ machineId: "m1", photoId: "p1", caption: "Bent bracket" }, NOW);
  assert.equal(photo.photo_caption, "Bent bracket");
});

test("minutesBetween rounds and clamps to one day", () => {
  assert.equal(minutesBetween("2026-12-08T09:00:00Z", NOW), 30);
  assert.equal(minutesBetween("2026-12-08T09:29:40Z", NOW), 0);
  assert.equal(minutesBetween("2026-12-10T09:00:00Z", NOW), 0);
  assert.equal(minutesBetween("2026-12-01T09:00:00Z", NOW), 1440);
});

test("pruneCache keeps the 50 machines opened last", () => {
  const entries: CacheEntry[] = Array.from({ length: 53 }, (_, i) => ({ machineId: `m${i}`, openedAt: 1000 + i }));
  const { keep, drop } = pruneCache(entries, 50);
  assert.equal(keep.length, 50);
  assert.deepEqual(drop.sort(), ["m0", "m1", "m2"]);
  assert.equal(keep[0].machineId, "m52");
});

test("cacheAgeLabel says how old a saved card is", () => {
  assert.equal(cacheAgeLabel("2026-12-08T09:29:30Z", NOW), "just now");
  assert.equal(cacheAgeLabel("2026-12-08T09:10:00Z", NOW), "20 min ago");
  assert.equal(cacheAgeLabel("2026-12-08T06:30:00Z", NOW), "3 h ago");
  assert.equal(cacheAgeLabel("2026-12-05T09:30:00Z", NOW), "3 days ago");
});
