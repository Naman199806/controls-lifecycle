import assert from "node:assert/strict";
import test from "node:test";
import { changeText, filtersQuery, parseFilters, portfolioHref, rankText, toCsv, visibleLines, visiblePlants } from "./logic";
import { samplePortfolio } from "./mock";

const q = (s: string) => new URLSearchParams(s);

test("filters round-trip through the address and bad values fall back to the defaults", () => {
  assert.deepEqual(parseFilters(q("")), { weeks: 13, plant: null, show: "all" });
  assert.deepEqual(parseFilters(q("weeks=4&plant=plant-akron&show=compared")), { weeks: 4, plant: "plant-akron", show: "compared" });
  assert.deepEqual(parseFilters(q("weeks=99&show=x")), { weeks: 13, plant: null, show: "all" });
  const f = parseFilters(q("weeks=4&plant=plant-akron"));
  assert.equal(filtersQuery(f), "weeks=4&plant=plant-akron");
  assert.equal(portfolioHref(f, { plant: null }), "/company/portfolio?weeks=4");
  assert.equal(portfolioHref({ weeks: 13, plant: null, show: "all" }), "/company/portfolio");
});

test("the compared-only filter keeps ranked rows; a plant filter keeps its lines", () => {
  const d = samplePortfolio(13);
  assert.ok(d.lines.some((l) => !l.comparable));
  assert.ok(visibleLines(d, { weeks: 13, plant: null, show: "compared" }).every((l) => l.comparable && l.rank != null));
  assert.ok(visibleLines(d, { weeks: 13, plant: "plant-akron", show: "all" }).every((l) => l.plant_id === "plant-akron"));
  assert.ok(visiblePlants(d, { weeks: 13, plant: null, show: "compared" }).every((p) => p.rank != null));
});

test("an unranked row says why, with a real minus sign for a fall", () => {
  assert.equal(rankText(null), "Not ranked");
  assert.equal(rankText(2), "#2");
  assert.equal(changeText(-1.04), "\u22121.0 pts");
  assert.equal(changeText(3.2), "+3.2 pts");
  assert.equal(changeText(null), "No change to show");
});

test("the sample has 3 plants, 4 and 13 week trends, and is labelled sample", () => {
  assert.equal(samplePortfolio(4).plants.length, 3);
  assert.ok(samplePortfolio(4).lines.every((l) => l.trend.length === 4));
  assert.ok(samplePortfolio(13).lines.every((l) => l.trend.length === 13 && l.sample));
  assert.equal(samplePortfolio(13).sample, true);
});

test("the CSV has one row per line, why a line is not compared, and defuses formulas", () => {
  const d = samplePortfolio(13);
  const csv = toCsv({ ...d, lines: [{ ...d.lines[0], line_name: "=SUM(1)" }, ...d.lines.slice(1)] });
  const rows = csv.trim().split("\r\n");
  assert.equal(rows.length, 1 + d.lines.length);
  assert.ok(rows[1].includes(`"'=SUM(1)"`));
  assert.ok(rows.some((r) => r.includes("Different KPI definition")));
});
