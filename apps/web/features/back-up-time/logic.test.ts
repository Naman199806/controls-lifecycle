import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { barPercent, upperSentence, digestLine, fixText, formatMinutes, formatRange, formatStopDate, hasNumber, headline, sampleKey, stopMeta } from "./logic";
import type { BackUpTimeEstimate, BackUpTimeQuery } from "./types";

// The rule's real answers for synthetic histories (pinned by the API tests).
const S: Record<"estimate" | "fallback" | "none", BackUpTimeEstimate> =
  JSON.parse(readFileSync(join(import.meta.dirname, "samples.json"), "utf8"));

test("minutes read the same as the Python rule", () => {
  assert.equal(formatMinutes(40), "40 min");
  assert.equal(formatMinutes(32.5), "33 min");
  assert.equal(formatMinutes(60), "1 h");
  assert.equal(formatMinutes(130), "2 h 10 min");
  assert.equal(formatRange(25, 55), "25 to 55 min");
  assert.equal(formatRange(50, 80), "50 min to 1 h 20 min");
});

test("the samples' sentences are rebuilt word for word from their numbers", () => {
  for (const e of [S.estimate, S.fallback]) {
    assert.ok(hasNumber(e));
    const rebuilt = `Usually running again in about ${formatMinutes(e.median_minutes!)} (${e.count} past stops; ${Math.round(e.coverage_target * 10)} in 10 within ${formatMinutes(e.upper_minutes!)}).`;
    // The API rounds the numbers to 0.1 min, so rebuild from them only where that cannot change a whole minute.
    assert.equal(rebuilt, e.sentence);
  }
});

test("a full estimate, a labelled fallback and no history", () => {
  assert.equal(S.estimate.basis, "machine_fault");
  assert.equal(headline(S.estimate), "About 40 min");
  assert.equal(digestLine(S.estimate), `Back-up time: ${S.estimate.sentence}`);

  assert.equal(S.fallback.basis, "line_fault");
  assert.equal(S.fallback.source, "work_orders");
  assert.match(digestLine(S.fallback), /Same fault on any machine of this line\.$/);

  assert.equal(S.none.median_minutes, null);
  assert.equal(S.none.stops.length, 0);
  assert.equal(headline(S.none), "Not enough history yet");
  assert.equal(digestLine(S.none), "Back-up time: Not enough history yet.");
  assert.ok(!hasNumber(S.none));
});

test("every past stop links to its record and says what fixed it", () => {
  for (const s of [...S.estimate.stops, ...S.fallback.stops]) assert.ok(s.link && s.link.startsWith("/machines/"));
  assert.equal(fixText(S.estimate.stops[2]), "Not recorded");
  assert.equal(fixText(S.estimate.stops[0]), "Reset the VFD, cleared F004");
  assert.equal(stopMeta(S.estimate.stops[0]), "Filler · F004 · Stop log");
  assert.equal(stopMeta(S.fallback.stops[0]), "Capper · J12 · Work order, timed by downtime field on the work order");
});

test("dates and bars", () => {
  assert.equal(formatStopDate("2026-12-08T01:00:00Z"), "Dec 8, 2026");
  assert.equal(formatStopDate("nope"), "nope");
  assert.equal(barPercent(95, S.estimate.stops), 50);
  assert.equal(barPercent(1, []), 0);
});

test("the offline mock picks a sample by fault or incident", () => {
  const q = (x: BackUpTimeQuery) => S[sampleKey(x)].basis;
  assert.equal(q({ lineId: "l", faultCode: "F004" }), "machine_fault");
  assert.equal(q({ lineId: "l", faultCode: " j12 " }), "line_fault");
  assert.equal(q({ lineId: "l", faultCode: "E77" }), "none");
  assert.equal(q({ incidentId: "inc-none" }), "none");
  assert.equal(q({ incidentId: "inc-1" }), "machine_fault");
});

test("the card's sentence is the calibrated bound in words (brief 167)", () => {
  assert.equal(upperSentence({ ...S.estimate, upper_minutes: 105, coverage_target: 0.8 }), "8 in 10 stops like this were running again within 1 h 45 min");
  assert.equal(upperSentence(S.none), null);
});
