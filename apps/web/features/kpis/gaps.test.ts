import { test } from "node:test";
import assert from "node:assert/strict";
import { gapLines, gapMinutes, lengthText, trendDays, trustWithGaps } from "./gaps";
import { translator } from "../../lib/i18n/all";

const gap = { start: "2026-12-02T00:00:00Z", end: "2026-12-04T00:00:00Z", reason: "the link dropped" };

test("a day with no data because nothing was read stays on the axis as an empty point", () => {
  const days = trendDays([{ key: "2026-12-01" }, { key: "2026-12-04" }], [gap]);
  assert.deepEqual(days.map((d) => [d.key, d.data != null]),
    [["2026-12-01", true], ["2026-12-02", false], ["2026-12-03", false], ["2026-12-04", true]]);
});

test("without gaps the trend is unchanged, and a part-day gap with data keeps its value", () => {
  assert.equal(trendDays([{ key: "2026-12-01" }, { key: "2026-12-04" }], []).length, 2);
  const part = { ...gap, start: "2026-12-01T03:00:00Z", end: "2026-12-01T04:00:00Z" };
  assert.deepEqual(trendDays([{ key: "2026-12-01" }], [part]).map((d) => d.data != null), [true]);
});

test("a trusted KPI over a gap says check, and names the stretch", () => {
  const trusted = { status: "trusted" as const, label: "Trusted", reasons: [], gaps: [], minutes_affected: 0 };
  const got = trustWithGaps(trusted, [gap]);
  assert.equal(got?.status, "check");
  assert.match(got?.reasons[0] ?? "", /not read/i);
  assert.equal(got?.gaps.length, 1);
  assert.equal(trustWithGaps(trusted, []), trusted);
  assert.equal(trustWithGaps(null, [gap])?.status, "check");
});

test("each gap reads as a stretch that is neither running nor stopped", () => {
  assert.match(gapLines([gap])[0], /Dec 2.*Dec 4/);
});

test("says how long was not read, in either language (brief 358)", () => {
  const es = translator("es");
  const two = [{ start: "2026-12-02T06:00:00Z", end: "2026-12-02T07:00:00Z", reason: "x" },
    { start: "2026-12-02T09:00:00Z", end: "2026-12-02T09:30:00Z", reason: "y" }];
  assert.equal(lengthText(gapMinutes(two), translator("en")), "1.5 h");
  assert.equal(lengthText(0.5, es), "menos de un minuto");
  assert.match(gapLines(two, es, "es")[0], /06:00 a .*07:00 UTC \(60 min\): x/);
});
