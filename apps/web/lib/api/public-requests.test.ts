import { test } from "node:test";
import assert from "node:assert/strict";
import { isPublicRequest, PUBLIC_REQUESTS } from "./public-requests";

test("a listed request matches with its token and query; nothing of the frame does", () => {
  assert.equal(isPublicRequest("GET", "/public/board/abc"), true);
  assert.equal(isPublicRequest("GET", "/auth/sso/discover?email=a%40b.example"), true);
  assert.equal(isPublicRequest("POST", "/public/board/abc"), false);
  for (const p of ["/tenants/me", "/me/profile", "/access/me", "/plants", "/focus", "/me/inbox/state", "/public/board/a/b"]) {
    assert.equal(isPublicRequest("GET", p), false, p);
  }
});

test("every entry names its page", () => {
  for (const r of PUBLIC_REQUESTS) assert.ok(r.path.startsWith("/") && r.page.length > 0, r.path);
});
