import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { DEFAULT_DISPLAY, nextSize, parseDisplay, wantsSunlight } from "./display";

describe("floor display", () => {
  it("defaults when nothing or junk is saved", () => {
    assert.deepEqual(parseDisplay(null), DEFAULT_DISPLAY);
    assert.deepEqual(parseDisplay("x"), DEFAULT_DISPLAY);
    assert.deepEqual(parseDisplay('{"contrast":true,"size":"huge"}'), { ...DEFAULT_DISPLAY, contrast: true });
  });
  it("cycles text size", () => {
    assert.equal(nextSize("normal"), "large");
    assert.equal(nextSize("xlarge"), "normal");
  });
  it("glove mode is on unless switched off", () => {
    assert.equal(parseDisplay("{}").glove, true);
    assert.equal(parseDisplay('{"glove":false}').glove, false);
  });
  it("sunlight follows the light sensor only in bright light", () => {
    assert.equal(wantsSunlight(20000), true);
    assert.equal(wantsSunlight(300), false);
    assert.equal(wantsSunlight(null), false);
  });
});
