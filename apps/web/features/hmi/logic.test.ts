import { test } from "node:test";
import assert from "node:assert/strict";
import {
  HMI_STATE, STALE_AFTER_MS, durationSince, headline, isStale, qrPath, seenBeforeText, shelfText, stateKey, tokenFrom,
  viewUrl,
} from "./logic";
import { mockHmiView } from "./mock";

const NOW = Date.parse("2026-12-08T06:10:00Z");

test("every state has a label and a glyph, not colour alone", () => {
  for (const s of Object.values(HMI_STATE)) assert.ok(s.label && s.glyph);
  assert.equal(new Set(Object.values(HMI_STATE).map((s) => s.glyph)).size, 5);
  assert.equal(stateKey("faulted"), "faulted");
  assert.equal(stateKey(null), "unknown");
  assert.equal(stateKey("exploded"), "unknown");
});

test("headline names the fault code and text", () => {
  assert.equal(headline({ state: "faulted", fault_code: "101", alarm_text: "Infeed jam" }), "Fault 101 · Infeed jam");
  assert.equal(headline({ state: "stopped", fault_code: "E-7", alarm_text: null }), "Stopped E-7");
  assert.equal(headline({ state: "running", fault_code: null, alarm_text: null }), "Running · no active fault");
  assert.equal(headline({ state: null, fault_code: null, alarm_text: null }), "No live data");
});

test("durations and staleness", () => {
  assert.equal(durationSince("2026-12-08T06:05:30Z", NOW), "4 min");
  assert.equal(durationSince("2026-12-08T05:05:00Z", NOW), "1 h 05 min");
  assert.equal(durationSince("2026-12-06T03:10:00Z", NOW), "2 d 3 h");
  assert.equal(durationSince(null, NOW), null);
  assert.equal(durationSince("nonsense", NOW), null);
  assert.equal(isStale(null, NOW), true);
  assert.equal(isStale(NOW - 1000, NOW), false);
  assert.equal(isStale(NOW - STALE_AFTER_MS - 1, NOW), true);
});

test("token comes only from t= and must look like an HMI token", () => {
  assert.equal(tokenFrom("?t=hmi_abcDEF123_-xyz"), "hmi_abcDEF123_-xyz");
  assert.equal(tokenFrom("?t=rk_live_abc"), null);
  assert.equal(tokenFrom("?t=hmi_<script>"), null);
  assert.equal(tokenFrom(""), null);
});

test("qr path draws runs of dark modules inside a quiet zone", () => {
  const { d, size } = qrPath(["110", "011"]);
  assert.equal(size, 2 + 8);                 // rows + quiet zone on both sides
  assert.equal(d, "M4 4h2v1h-2zM5 5h2v1h-2z");
  const real = mockHmiView("m", NOW).open_incident!.qr!;
  assert.ok(real.length >= 21 && real.every((r) => r.length === real.length && /^[01]+$/.test(r)));
});

test("seen before, shelf and view links read plainly", () => {
  assert.equal(seenBeforeText(null, NOW), null);
  assert.equal(seenBeforeText({ count: 0, last_at: null, last_minutes: null, fixes: [] }, NOW), "First time on this machine");
  assert.equal(seenBeforeText({ count: 1, last_at: "2026-12-02T06:10:00Z", last_minutes: 12.4, fixes: [] }, NOW),
    "Seen 1 time before · last 6 d ago, down 12 min");
  assert.equal(shelfText(0), "None on the shelf");
  assert.equal(shelfText(3), "3 on the shelf");
  assert.equal(viewUrl("https://app.test/", "/hmi/m1?t=hmi_x"), "https://app.test/hmi/m1?t=hmi_x");
});

test("mock view is read-only and complete", () => {
  const v = mockHmiView("m1", NOW);
  assert.equal(v.read_only, true);
  assert.equal(v.refresh_seconds, 5);
  assert.ok(v.faults[0].first_checks.length > 0 && v.spares.length > 0 && v.open_incident);
});
