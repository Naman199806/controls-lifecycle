import { test } from "node:test";
import assert from "node:assert/strict";
import { isFramelessPath, isPublicPath, safeNext } from "./paths";

test("safeNext keeps same-site paths", () => {
  assert.equal(safeNext("/plants/p1?x=1"), "/plants/p1?x=1");
});

test("safeNext rejects open redirects and junk", () => {
  for (const bad of [null, undefined, "", "https://evil.example", "//evil.example", "/\\evil.example", "plants"]) {
    assert.equal(safeNext(bad), "/plants");
  }
});

test("login, auth callback and assets are public", () => {
  assert.ok(isPublicPath("/login"));
  assert.ok(isPublicPath("/auth/callback"));
  assert.ok(isPublicPath("/favicon.ico"));
  assert.ok(isPublicPath("/hmi/mach-filler"));
  assert.ok(isPublicPath("/unsubscribe"));          // the link in an email works without signing in
  assert.ok(!isPublicPath("/hmi/setup/mach-filler"));
  assert.ok(!isPublicPath("/plants"));
  assert.ok(!isPublicPath("/"));
  assert.ok(!isPublicPath("/loginx"));
});

test("pages without the frame, and the ones that look like them but have it (brief 384)", () => {
  for (const p of ["/login", "/invite/tok", "/screen/l1", "/tickets/board/t", "/tickets/guest/t", "/before-visit/list", "/floor", "/floor/t/x", "/hmi/m1", "/embed/line/l1", "/it-review/t", "/trust"]) {
    assert.equal(isFramelessPath(p), true, p);
  }
  for (const p of ["/", "/plants", "/onboarding", "/tickets", "/hmi", "/hmi/setup/m1", "/embed/setup", "/floor/labels", "/try", "/loginx"]) {
    assert.equal(isFramelessPath(p), false, p);
  }
});
