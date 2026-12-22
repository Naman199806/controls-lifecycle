import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { contrastRatio } from "./contrast";
import { holdProgress, MIN_TARGET_PX, offlineText, sheetShouldClose, smallTargets, STATUS_MARK, swipeDirection, totalWaiting, waitingLines } from "./glove";

const css = readFileSync(new URL("../../app/globals.css", import.meta.url), "utf8");
const block = /\[data-floor-contrast="on"\]\s*\{([^}]*)\}/.exec(css)?.[1] ?? "";
const v = (name: string) => new RegExp(`--color-${name}:\\s*(#[0-9a-fA-F]{3,6})`).exec(block)?.[1] ?? "";

describe("glove rules", () => {
  it("a hold must run to the end", () => {
    assert.equal(holdProgress(0), 0);
    assert.equal(holdProgress(600), 0.5);
    assert.equal(holdProgress(5000), 1);
  });
  it("swipes need distance and mostly sideways movement", () => {
    assert.equal(swipeDirection(80, 5), "right");
    assert.equal(swipeDirection(-80, 10), "left");
    assert.equal(swipeDirection(30, 0), null);
    assert.equal(swipeDirection(80, 70), null);
  });
  it("a sheet closes on a long pull down", () => {
    assert.equal(sheetShouldClose(20), false);
    assert.equal(sheetShouldClose(90), true);
  });
  it("finds targets under 56 px", () => {
    const bad = smallTargets([{ label: "ok", width: 120, height: 56 }, { label: "thin", width: 120, height: 40 }, { label: "narrow", width: 30, height: 60 }]);
    assert.deepEqual(bad.map((b) => b.label), ["thin", "narrow"]);
    assert.equal(MIN_TARGET_PX, 56);
  });
  it("status always has a shape and a word", () => {
    for (const m of Object.values(STATUS_MARK)) { assert.ok(m.shape.length > 0); assert.match(m.key, /^status\./); }
    assert.equal(new Set(Object.values(STATUS_MARK).map((m) => m.shape)).size, 4);
  });
});

describe("offline counts", () => {
  const w = { tickets: 1, logs: 0, reasons: 2, rounds: 0, changeovers: 0 };
  it("adds every queue", () => assert.equal(totalWaiting(w), 3));
  it("says '3 waiting to send' and that it is saved on the phone only", () => {
    assert.equal(offlineText(3, true), "3 waiting to send");
    assert.match(offlineText(3, false), /3 waiting to send.*only/);
    assert.equal(offlineText(0, true), "");
    assert.match(offlineText(0, false), /No signal/);
  });
  it("lists only what waits", () => assert.deepEqual(waitingLines(w), ["1 ticket", "2 stop reasons"]));
});

describe("sunlight theme", () => {
  it("is defined in the floor CSS layer", () => assert.ok(block.length > 0, "no [data-floor-contrast=on] block in globals.css"));
  const pairs: [string, string][] = [
    ["ink", "canvas"], ["ink", "surface"], ["ink", "surface-sunken"], ["ink-muted", "canvas"], ["ink-muted", "surface-sunken"],
    ["accent-ink", "accent"], ["accent-ink", "accent-strong"], ["ink", "accent-soft"],
    ["danger", "surface"], ["danger", "danger-soft"], ["success", "surface"], ["success", "success-soft"], ["info", "surface"], ["info", "info-soft"],
  ];
  for (const [fg, bg] of pairs) {
    it(`${fg} on ${bg} is at least 7:1`, () => {
      assert.ok(v(fg) && v(bg), `missing ${fg} or ${bg}`);
      assert.ok(contrastRatio(v(fg), v(bg)) >= 7, `${fg} ${v(fg)} on ${bg} ${v(bg)} = ${contrastRatio(v(fg), v(bg)).toFixed(2)}`);
    });
  }
  it("has a glove layer with 56 px targets and 12 px gaps", () => {
    assert.match(css, /--floor-target:\s*56px/);
    assert.match(css, /--floor-gap:\s*12px/);
  });
});
