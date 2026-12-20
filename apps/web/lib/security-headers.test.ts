/** Brief 295: the web app's security headers. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { contentSecurityPolicy, securityHeaders } from "../next.config.security";

const PROD = { NODE_ENV: "production", NEXT_PUBLIC_INGEST_URL: "https://api.example.test/v1", NEXT_PUBLIC_SUPABASE_URL: "https://proj.supabase.co" };

test("production CSP forbids eval, plugins, framing and base-tag tricks", () => {
  const csp = contentSecurityPolicy(PROD);
  assert.doesNotMatch(csp, /unsafe-eval/);
  for (const d of ["object-src 'none'", "base-uri 'self'", "frame-ancestors 'none'", "form-action 'self'", "default-src 'self'"]) {
    assert.ok(csp.includes(d), d);
  }
});

test("connect-src names exactly the API and identity provider, no wildcards", () => {
  const csp = contentSecurityPolicy(PROD);
  const connect = csp.split("; ").find((d) => d.startsWith("connect-src"))!;
  assert.equal(connect, "connect-src 'self' https://api.example.test https://proj.supabase.co");
  assert.doesNotMatch(connect, /\*|https:(?!\/\/)/);
});

test("development allows eval and local servers; production never does", () => {
  const dev = contentSecurityPolicy({ NODE_ENV: "development" });
  assert.match(dev, /unsafe-eval/);
  assert.match(dev, /localhost/);
  assert.doesNotMatch(contentSecurityPolicy(PROD), /localhost/);
});

test("every page gets HSTS in production, nosniff and a no-frame rule", () => {
  const rules = securityHeaders(PROD);
  const all = Object.fromEntries(rules[0].headers.map((h) => [h.key, h.value]));
  assert.match(all["Strict-Transport-Security"], /max-age=31536000; includeSubDomains/);
  assert.equal(all["X-Content-Type-Options"], "nosniff");
  assert.equal(all["X-Frame-Options"], "DENY");
  assert.ok(all["Content-Security-Policy"].includes("frame-ancestors 'none'"));
  assert.equal(securityHeaders({ NODE_ENV: "development" })[0].headers.some((h) => h.key === "Strict-Transport-Security"), false);
});

test("embed panels are left to proxy.ts: no CSP or X-Frame-Options from here", () => {
  const [page, embed] = securityHeaders(PROD);
  assert.equal(page.source, "/((?!embed).*)");
  assert.equal(new RegExp(`^${page.source}$`).test("/embed/machine/abc"), false);
  assert.equal(new RegExp(`^${page.source}$`).test("/lines/1"), true);
  assert.equal(embed.source, "/embed/:path*");
  assert.ok(!embed.headers.some((h) => h.key === "Content-Security-Policy" || h.key === "X-Frame-Options"));
});

test("no cross-origin isolation headers: COOP breaks cross-origin login redirects in automated browsers and CORP breaks images served across sites", () => {
  for (const rule of securityHeaders(PROD)) {
    assert.ok(!rule.headers.some((h) => /^Cross-Origin-/i.test(h.key)), rule.source);
  }
});
