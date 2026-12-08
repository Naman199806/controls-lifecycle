import { test } from "node:test";
import assert from "node:assert/strict";
import { discoverSso, ssoLookupEmail, ssoView } from "./sso";

test("only a plausible work email is looked up, trimmed", () => {
  assert.equal(ssoLookupEmail("  ana@plant.example "), "ana@plant.example");
  for (const bad of ["", "ana", "ana@", "@plant.example", "ana@plant", "a b@plant.example"]) assert.equal(ssoLookupEmail(bad), null);
});

test("no SSO, or no URL to start it, keeps email sign-in", () => {
  assert.deepEqual(ssoView(null), { mode: "email" });
  assert.deepEqual(ssoView({ sso: false, enforced: false }), { mode: "email" });
  assert.deepEqual(ssoView({ sso: true, enforced: true, provider: "azure", provider_name: "Microsoft Entra ID", authorize_url: null }), { mode: "email" });
});

test("available SSO adds a button; enforced SSO is the only way in", () => {
  const found = { sso: true, provider: "azure" as const, provider_name: "Microsoft Entra ID", authorize_url: "https://x.supabase.co/auth/v1/authorize?p=1" };
  assert.deepEqual(ssoView({ ...found, enforced: false }),
    { mode: "sso-optional", label: "Continue with Microsoft Entra ID SSO", url: found.authorize_url });
  assert.equal(ssoView({ ...found, enforced: true }).mode, "sso-only");
  assert.deepEqual(ssoView({ ...found, provider_name: null, enforced: false }), { mode: "sso-optional", label: "Continue with SSO", url: found.authorize_url });
});

test("discoverSso asks the public endpoint and never throws", async () => {
  const calls: unknown[] = [];
  const ok = await discoverSso("ana@plant.example", "https://app.example/auth/callback", async (path, o) => {
    calls.push([path, o?.query]);
    return { sso: false, enforced: false };
  });
  assert.deepEqual(ok, { sso: false, enforced: false });
  assert.deepEqual(calls, [["/auth/sso/discover", { email: "ana@plant.example", redirect_to: "https://app.example/auth/callback" }]]);
  assert.equal(await discoverSso("ana@plant.example", "x", async () => { throw new Error("down"); }), null);
  assert.equal(await discoverSso("nope", "x", async () => { throw new Error("not called"); }), null);
});
