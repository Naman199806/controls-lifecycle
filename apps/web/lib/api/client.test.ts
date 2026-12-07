import { test } from "node:test";
import assert from "node:assert/strict";
import { createClient } from "./client";

function capture() {
  const seen: Headers[] = [];
  const fetch = (async (_url: string, init: RequestInit) => {
    seen.push(new Headers(init.headers));
    return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
  }) as unknown as typeof globalThis.fetch;
  return { seen, fetch };
}

test("sends Authorization: Bearer when the token provider returns a token", async () => {
  const { seen, fetch } = capture();
  const c = createClient({ baseUrl: "http://api", fetch, getAccessToken: async () => "tok123" });
  await c.get("/plants");
  assert.equal(seen[0].get("Authorization"), "Bearer tok123");
});

test("omits Authorization when there is no session", async () => {
  const { seen, fetch } = capture();
  const c = createClient({ baseUrl: "http://api", fetch, getAccessToken: async () => null });
  await c.get("/plants");
  assert.equal(seen[0].get("Authorization"), null);
});

test("omits Authorization with no provider (mock / API-key mode)", async () => {
  const { seen, fetch } = capture();
  const c = createClient({ baseUrl: "http://api", fetch });
  await c.get("/plants");
  assert.equal(seen[0].get("Authorization"), null);
});
