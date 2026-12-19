import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { overallLine, sortChecks, statusBadge, validateTrustRequest } from "./logic";
import { mockSelfCheck } from "./mock";
import { ON_SITE_NOTE, PACK, PREFLIGHT, SUB_PROCESSORS, SUMMARY } from "./trust-content";
import type { SelfCheck } from "./types";

const DOCS = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..", "..", "docs", "security");
const check = (key: string, status: SelfCheck["checks"][number]["status"]) => ({ key, label: key, status, detail: "", proof: "" });
const mk = (...s: Array<SelfCheck["checks"][number]["status"]>): SelfCheck => ({ checked_at: "2027-01-05T12:00:00Z", overall: "ok", checks: s.map((x, i) => check(`c${i}`, x)) });

test("overall line never calls unmeasured checks fine", () => {
  assert.equal(overallLine(mk("ok", "ok")), "All 2 checks passed.");
  assert.equal(overallLine(mk("ok", "unknown")), "1 of 2 checks passed; 1 could not be measured here.");
  assert.equal(overallLine(mk("ok", "warn", "unknown")), "1 of 3 checks need a look; none failed.");
  assert.equal(overallLine(mk("ok", "fail", "warn")), "1 of 3 checks need fixing.");
  assert.equal(overallLine(mk()), "No checks ran.");
});

test("failures sort first, order inside a group is kept", () => {
  const out = sortChecks([check("a", "ok"), check("b", "unknown"), check("c", "fail"), check("d", "warn"), check("e", "fail")]);
  assert.deepEqual(out.map((c) => c.key), ["c", "e", "d", "b", "a"]);
});

test("each status has a label, and an unexpected one falls back to can't tell", () => {
  assert.equal(statusBadge("fail").tone, "danger");
  assert.equal(statusBadge("ok").label, "OK");
  assert.equal(statusBadge("weird" as never).label, "Can't tell");
});

test("trust request validation", () => {
  const ok = { name: "Pat", company: "Example Plant", email: "pat@plant.example.com", note: "" };
  assert.deepEqual(validateTrustRequest(ok), {});
  assert.deepEqual(Object.keys(validateTrustRequest({ name: " ", company: "", email: "pat@", note: "x".repeat(1001) })).sort(), ["company", "email", "name", "note"]);
});

test("offline sample has every check the API returns", () => {
  assert.deepEqual(mockSelfCheck().checks.map((c) => c.key), ["tls", "rls", "audit", "backups", "collector"]);
});

test("the sub-processors on the page are the ones in docs/security/sub-processors.md", () => {
  const md = readFileSync(join(DOCS, "sub-processors.md"), "utf8");
  for (const s of SUB_PROCESSORS) {
    for (const part of s.name.split(" or ")) assert.ok(md.includes(part), `${part} is on the page but not in the document`);
  }
  assert.match(ON_SITE_NOTE, /no sub-processors/i);
});

test("every download and every 'read the detail' link is a real file in the pack", () => {
  const files = new Set<string>();
  for (const n of readdirSync(DOCS)) files.add(n);
  files.add(PREFLIGHT.file);
  for (const p of [...PACK, PREFLIGHT]) {
    const real = p.file.includes("/") ? readFileSync(join(DOCS, p.file), "utf8").length > 0 : files.has(p.file);
    assert.ok(real, `${p.file} missing`);
  }
  for (const s of SUMMARY) assert.ok(files.has(s.doc), `${s.doc} missing`);
  assert.equal(new Set(PACK.map((p) => p.file)).size, PACK.length);
});

test("the summary does not promise what the pack marks as planned", () => {
  const text = SUMMARY.map((s) => s.text).join(" ");
  assert.doesNotMatch(text, /SOC 2 (Type II )?(certified|compliant)|ISO 27001 (certified|compliant)|pen(etration)? test(ed)?/i);
  assert.match(text, /5 minutes/);
});
