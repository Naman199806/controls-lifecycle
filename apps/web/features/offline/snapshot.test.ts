import { test } from "node:test";
import assert from "node:assert/strict";
import { isStaleAt, makeSnapshot, offlineLine, validSnapshot } from "./snapshot";
import { kioskLevel, reconnectDelay, shouldReload, staleWords } from "./kiosk";

const at = (h: number, m: number) => new Date(2026, 0, 5, h, m).toISOString();

test("offlineLine: empty online, 'Offline, showing 10:42' offline", () => {
  assert.equal(offlineLine({ online: true, savedAt: at(10, 42) }), "");
  assert.equal(offlineLine({ online: false, savedAt: at(10, 42), now: new Date(2026, 0, 5, 11, 30) }), "Offline, showing 10:42");
  assert.equal(offlineLine({ online: false, savedAt: null }), "Offline, nothing saved to show yet");
  assert.match(offlineLine({ online: false, savedAt: at(10, 42), now: new Date(2026, 0, 7, 8, 0) }), /^Offline, showing 5 Jan 10:42$/);
});

test("validSnapshot rejects junk and week-old copies", () => {
  const now = new Date(2026, 0, 5, 12, 0);
  assert.ok(validSnapshot(makeSnapshot({ a: 1 }, now), now));
  assert.equal(validSnapshot(null, now), null);
  assert.equal(validSnapshot({ savedAt: "nope", data: 1 }, now), null);
  assert.equal(validSnapshot(makeSnapshot(1, new Date(2025, 11, 20)), now), null);
});

test("isStaleAt", () => {
  assert.equal(isStaleAt(null, 1000, 10), true);
  assert.equal(isStaleAt(new Date(1000).toISOString(), 1005, 10), false);
  assert.equal(isStaleAt(new Date(1000).toISOString(), 1100, 10), true);
});

test("kiosk: live, stale (old data or no signal) and offline (nothing yet)", () => {
  assert.equal(kioskLevel({ online: true, fetchedAt: 1000, now: 2000 }), "live");
  assert.equal(kioskLevel({ online: true, fetchedAt: 1000, now: 200_000 }), "stale");
  assert.equal(kioskLevel({ online: false, fetchedAt: 1000, now: 2000 }), "stale");
  assert.equal(kioskLevel({ online: true, fetchedAt: null, now: 2000 }), "offline");
});

test("kiosk reconnect backs off to a minute and a long gap reloads once", () => {
  assert.deepEqual([1, 2, 3, 4, 5, 9].map(reconnectDelay), [5000, 10000, 20000, 40000, 60000, 60000]);
  assert.equal(shouldReload(null, 1e9), false);
  assert.equal(shouldReload(0, 5 * 60_000), false);
  assert.equal(shouldReload(0, 11 * 60_000), true);
});

test("kiosk stale words carry the time of the data", () => {
  assert.equal(staleWords("live", null), "");
  assert.match(staleWords("stale", at(10, 42)), /^STALE\. Showing data from 10:42$/);
  assert.match(staleWords("offline", null), /Trying to reconnect/);
});
