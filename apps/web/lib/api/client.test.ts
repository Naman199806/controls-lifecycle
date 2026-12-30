import { test } from "node:test";
import assert from "node:assert/strict";
import { createClient, forgetSharedReads, setActiveTenantId } from "./client";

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

test("sends X-Tenant-ID when a tenant is selected", async () => {
  const { seen, fetch } = capture();
  const c = createClient({ baseUrl: "http://api", fetch, getTenantId: () => "t-2" });
  await c.get("/plants");
  assert.equal(seen[0].get("X-Tenant-ID"), "t-2");
});

test("uses the module-level active tenant and omits the header when none is set", async () => {
  const { seen, fetch } = capture();
  const c = createClient({ baseUrl: "http://api", fetch });
  setActiveTenantId("t-9");
  await c.get("/plants");
  setActiveTenantId(null);
  await c.get("/plants");
  assert.equal(seen[0].get("X-Tenant-ID"), "t-9");
  assert.equal(seen[1].get("X-Tenant-ID"), null);
});

/** A fetch that answers only when told to, counting what went out. */
function held() {
  const out: string[] = [];
  const open: (() => void)[] = [];
  const fetch = ((url: string, init: RequestInit) => new Promise<Response>((done) => {
    out.push(`${init.method} ${url}`);
    open.push(() => done(new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } })));
  })) as unknown as typeof globalThis.fetch;
  const answer = () => { for (const f of open.splice(0)) f(); };
  return { out, fetch, answer };
}
const tick = () => new Promise((r) => setTimeout(r, 0));

test("the same read asked twice at once goes out once; asked again later it goes out again (brief 384)", async () => {
  const { out, fetch, answer } = held();
  const c = createClient({ baseUrl: "http://api", fetch, wakeOnColdStart: false });
  const both = [c.get("/parts"), c.get("/parts"), c.get("/parts", { query: { limit: 1 } })];
  await tick();
  assert.equal(out.length, 2);
  answer();
  await Promise.all(both);
  const later = c.get("/parts");
  await tick();
  assert.equal(out.length, 3);
  answer();
  await later;
});

test("a read after a write, or for another company, does not join one already on its way (brief 384)", async () => {
  const { out, fetch, answer } = held();
  let tenant = "a";
  const c = createClient({ baseUrl: "http://api", fetch, wakeOnColdStart: false, getTenantId: () => tenant });
  const all = [c.get("/plants")];
  tenant = "b";
  all.push(c.get("/plants"));
  all.push(c.post("/plants"));
  all.push(c.get("/plants"));
  await tick();
  assert.equal(out.length, 4);
  answer();
  await Promise.all(all);
});

test("a read the frame and the page share is reused for a moment, others are not, and a write drops it (brief 384)", async () => {
  const { out, fetch, answer } = held();
  const c = createClient({ baseUrl: "http://api", fetch, wakeOnColdStart: false });
  const ask = async (path: string) => { const p = c.get(path); await tick(); answer(); await p; };
  await ask("/focus");
  await ask("/focus");
  assert.equal(out.length, 1);
  await ask("/jobs/1");
  await ask("/jobs/1");
  assert.equal(out.length, 3);
  const write = c.put("/focus");
  await tick();
  answer();
  await write;
  await ask("/focus");
  assert.equal(out.length, 5);
});

test("a read that overtook a write is not kept, and the next person never gets the last one's answer (brief 384)", async () => {
  const out: string[] = [];
  const open: (() => void)[] = [];
  const fetch = ((url: string, init: RequestInit) => new Promise<Response>((done) => {
    out.push(`${init.method} ${url}`);
    open.push(() => done(new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } })));
  })) as unknown as typeof globalThis.fetch;
  const c = createClient({ baseUrl: "http://api", fetch, wakeOnColdStart: false });
  const write = c.put("/focus");
  const early = c.get("/focus");
  await tick();
  open[1]();
  await early;
  open[0]();
  await write;
  const after = c.get("/focus");
  await tick();
  assert.equal(out.length, 3);
  open[2]();
  await after;
  forgetSharedReads();
  const next = c.get("/focus");
  await tick();
  assert.equal(out.length, 4);
  open[3]();
  await next;
});
