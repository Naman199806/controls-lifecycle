import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { DEFAULT_DISPLAY, nextSize, parseDisplay } from "./display";

describe("floor display", () => {
  it("defaults when nothing or junk is saved", () => {
    assert.deepEqual(parseDisplay(null), DEFAULT_DISPLAY);
    assert.deepEqual(parseDisplay("x"), DEFAULT_DISPLAY);
    assert.deepEqual(parseDisplay('{"contrast":true,"size":"huge"}'), { contrast: true, size: "normal" });
  });
  it("cycles text size", () => {
    assert.equal(nextSize("normal"), "large");
    assert.equal(nextSize("xlarge"), "normal");
  });
});
