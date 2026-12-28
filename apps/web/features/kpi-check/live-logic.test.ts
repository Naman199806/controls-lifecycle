import assert from "node:assert/strict";
import { test } from "node:test";
import { translator } from "../../lib/i18n/index";
import { answer, figure, largest, signed, sourceText, theirEdge, typedNumber } from "./live-logic";
import { sampleLiveCheck } from "./live-sample";

const en = translator("en");

test("figures carry their unit and differences their sign", () => {
  assert.equal(figure(en, "oee", 83.333), "83.3%");
  assert.equal(figure(en, "downtime_minutes", 32), "32 min");
  assert.equal(figure(en, "good", null), "—");
  assert.equal(signed(en, "oee", -0.42), "-0.4 points");
  assert.equal(signed(en, "stops", 2), "+2");
});

test("sources are named in the reader's language", () => {
  assert.equal(sourceText(en, "typed by Priya Shah, 2026-12-02"), "Typed by Priya Shah, 2026-12-02");
  assert.equal(sourceText(en, "live connection · PLC"), "Live connection · PLC");
  assert.equal(sourceText(en, "export: counts.csv row 2"), "Their export: counts.csv row 2");
});

test("the answer counts what was not compared, and gives no verdict without limits", () => {
  const c = sampleLiveCheck("line-a1", "Line 1");
  assert.equal(answer(en, c).tone, "bad");
  assert.match(answer(en, c).text, /1 of 3 shifts/);
  assert.match(answer(en, { ...c, limits: null }).text, /No limits agreed/);
});

test("the largest unexplained stops come first", () => {
  const got = largest(sampleLiveCheck("line-a1", "Line 1"));
  assert.deepEqual(got.map((x) => Math.abs(x.pair.minutes)), [18, 7]);
});

test("their shift edge is read on the line's clock, across midnight too", () => {
  assert.equal(theirEdge("2026-12-01T06:00:00Z", "06:30", "UTC"), "2026-12-01T06:30:00.000Z");
  assert.equal(theirEdge("2026-12-01T22:00:00Z", "00:00", "UTC"), "2026-12-02T00:00:00.000Z");
  assert.equal(typedNumber(" "), null);
  assert.equal(typedNumber("12,5"), 12.5);
});
