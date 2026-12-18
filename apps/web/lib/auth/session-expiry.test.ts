import { test } from "node:test";
import assert from "node:assert/strict";
import { loginUrlFor } from "./session-expiry";

test("returns to the same page, query included", () => {
  assert.equal(loginUrlFor("/tickets", "?id=4"), "/login?next=%2Ftickets%3Fid%3D4");
});
test("does not loop from login, and ignores junk", () => {
  assert.equal(loginUrlFor("/login", "?next=/x"), "/login");
  assert.equal(loginUrlFor("//evil.com"), "/login?next=%2Fplants");
});
