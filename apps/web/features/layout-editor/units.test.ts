import assert from "node:assert/strict";
import { test } from "node:test";
import { formatLength, grids, parseLength } from "./units";

test("metres by default: a bare number is in the person's unit", () => {
  assert.equal(parseLength("2.4", "m"), 2400);
  assert.equal(parseLength("2,4", "m"), 2400);
  assert.equal(parseLength("8", "ft"), 2438.4);
});

test("a typed unit wins over the setting", () => {
  for (const unit of ["m", "ft"] as const) {
    assert.equal(parseLength("2.4 m", unit), 2400);
    assert.equal(parseLength("240cm", unit), 2400);
    assert.equal(parseLength("2400 mm", unit), 2400);
    assert.equal(parseLength("8 ft", unit), 2438.4);
    assert.equal(parseLength("8'", unit), 2438.4);
    assert.equal(parseLength("7' 10", unit), 2387.6);
    assert.equal(parseLength("7'10\"", unit), 2387.6);
    assert.equal(parseLength("7 ft 10 in", unit), 2387.6);
    assert.equal(parseLength("7′ 10″", unit), 2387.6);
    assert.equal(parseLength("10 in", unit), 254);
  }
});

test("what is not a length is refused", () => {
  for (const bad of ["", "  ", "abc", "-2", "2 m 3", "7' ft", "1e3", "2..4", "m"]) assert.equal(parseLength(bad, "m"), null, bad);
});

test("lengths are shown in metres or in feet and inches, and read back the same", () => {
  assert.equal(formatLength(2400, "m"), "2.4 m");
  assert.equal(formatLength(30_000, "m"), "30 m");
  assert.equal(formatLength(2450, "m"), "2.45 m");
  assert.equal(formatLength(2387.6, "ft"), "7′ 10″");
  assert.equal(formatLength(2438.4, "ft"), "8′");
  assert.equal(formatLength(254, "ft"), "10″");
  for (const mm of [100, 2000, 12_345, 30_000]) {
    assert.ok(Math.abs(parseLength(formatLength(mm, "ft"), "ft")! - mm) <= 12.7, String(mm));
    assert.ok(Math.abs(parseLength(formatLength(mm, "m"), "m")! - mm) <= 5, String(mm));
  }
});

test("snap steps suit the unit and are stored in millimetres", () => {
  assert.equal(grids("m")[0], 0);
  assert.equal(grids("m")[2], 100);
  assert.equal(grids("ft")[2], 76.2);
  assert.equal(grids("m").length, grids("ft").length);
});
