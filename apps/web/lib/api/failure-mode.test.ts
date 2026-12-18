import { test } from "node:test";
import assert from "node:assert/strict";
import { emptied, failureError, readFailure } from "./failure-mode";

test("readFailure accepts known modes only", () => {
  assert.deepEqual(readFailure('{"mode":"500","only":"/x"}'), { mode: "500", only: "/x" });
  assert.equal(readFailure('{"mode":"boom"}'), null);
  assert.equal(readFailure("nope"), null);
  assert.equal(readFailure(null), null);
});

test("failureError gives the status each mode stands for", () => {
  assert.equal(failureError("500").status, 500);
  assert.equal(failureError("403").status, 403);
  assert.equal(failureError("404").status, 404);
  assert.equal(failureError("offline").code, "CLIENT_NETWORK");
  assert.equal(failureError("timeout").code, "CLIENT_TIMEOUT");
});

test("emptied keeps the shape", () => {
  assert.deepEqual(emptied([1, 2]), []);
  assert.deepEqual(emptied({ items: [1], next_cursor: "a" }), { items: [], next_cursor: "a" });
  assert.deepEqual(emptied({ a: 1 }), { a: 1 });
});
