import { test } from "node:test";
import assert from "node:assert/strict";
import { diagnosisText, groupChecks, headline, nextFix } from "./logic";
import { mockDoctor } from "./mock";

test("groups env checks before live services, keeping the API's order", () => {
  const g = groupChecks(mockDoctor().checks);
  assert.equal(g.env.length, 15);
  assert.deepEqual(g.services.map((c) => c.key), ["database", "migrations", "jwks", "storage", "jobs", "cors", "web_target"]);
});

test("next fix is the first failing check", () => {
  assert.equal(nextFix(mockDoctor())?.key, "env:S3_SECRET_ACCESS_KEY");
  const green = { ok: true, passed: 1, failed: 0, checks: [{ key: "jobs", name: "jobs", ok: true, detail: "inline, no Redis", fix: null }] };
  assert.equal(nextFix(green), null);
  assert.equal(headline(green), "All 1 checks pass. Ready to go live.");
});

test("headline counts failures", () => {
  assert.equal(headline(mockDoctor()), "4 of 22 checks fail");
  assert.equal(headline({ ok: false, passed: 0, failed: 0, checks: [] }), "No checks ran");
});

test("diagnosis has names and results only, never a fix text", () => {
  const r = mockDoctor();
  const t = diagnosisText(r, new Date("2026-12-09T15:04:00Z"));
  assert.match(t, /^Racklore go-live doctor, 2026-12-09 15:04 UTC\n4 of 22 checks fail\n\n/);
  assert.match(t, /FAIL {2}env S3_SECRET_ACCESS_KEY: missing/);
  assert.match(t, /PASS {2}jobs: inline, no Redis/);
  for (const c of r.checks) if (c.fix) assert.ok(!t.includes(c.fix));
  assert.equal(t.split("\n").length, 3 + r.checks.length);
});
