import assert from "node:assert/strict";
import { test } from "node:test";
import { offFloor } from "./prefs";

test("a desk that never chose keeps normal targets outside /floor", () => {
  assert.deepEqual(offFloor(null, null), { glove: false, contrast: false });
  assert.deepEqual(offFloor(JSON.stringify({ contrast: true, glove: true }), null), { glove: false, contrast: true });
});

test("a device that chose glove mode gets it on every floor page, and can turn it off again", () => {
  assert.equal(offFloor(JSON.stringify({ glove: true }), "1").glove, true);
  assert.equal(offFloor(JSON.stringify({ glove: false }), "1").glove, false);
  assert.equal(offFloor("{broken", "1").glove, true);
});
