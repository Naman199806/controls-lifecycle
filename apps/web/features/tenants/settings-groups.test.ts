/** Brief 375: the settings menu in groups with plain names; what only our own staff uses is not in it. */
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import en from "../../messages/settingsnav/en.json" with { type: "json" };
import es from "../../messages/settingsnav/es.json" with { type: "json" };
import { SETTINGS_GROUPS, STAFF_PAGES } from "./settings-groups";

const hrefs: string[] = SETTINGS_GROUPS.flatMap((g) => g.items.map((i) => i.href));

test("four groups, the everyday ones first", () => {
  assert.deepEqual(SETTINGS_GROUPS.map((g) => (en as Record<string, string>)[`settingsnav.group_${g.key}`]), ["People", "Your plant", "Connections", "Company"]);
  assert.equal(hrefs[0], "/settings/team");
  assert.equal(new Set(hrefs).size, hrefs.length);
});

test("references, case studies and product analytics left the customer's settings but still have their pages", () => {
  assert.deepEqual(STAFF_PAGES.map((p) => p.href), ["/settings/references", "/settings/case-studies", "/settings/product-analytics"]);
  for (const p of STAFF_PAGES) {
    assert.equal(hrefs.includes(p.href), false, p.href);
    assert.ok(readdirSync(join(import.meta.dirname, "../../app", p.href)).includes("page.tsx"), p.href);
  }
  const security = readFileSync(join(import.meta.dirname, "../../app/settings/security/page.tsx"), "utf8");
  assert.match(security, /href="\/settings\/product-analytics"/, "a customer keeps their off switch");
});

test("every entry has its words in English and Spanish", () => {
  const words = [...SETTINGS_GROUPS.map((g) => `group_${g.key}`), ...SETTINGS_GROUPS.flatMap((g) => g.items.flatMap((i) => [i.key, `${i.key}_hint`]))];
  for (const k of words) for (const [name, c] of [["en", en], ["es", es]] as const) assert.ok((c as Record<string, string>)[`settingsnav.${k}`], `${name}: ${k}`);
});

test("every entry the menu had before is still in it, or is one of ours", () => {
  const before = ["guide", "team", "org", "lines", "api-keys", "developers", "company", "integrations", "integrations/connections", "integrations/partners",
    "plan", "focus", "references", "case-studies", "loss-tree", "kpis", "permissions", "access", "ai-usage", "product-analytics", "links", "audit", "notifications", "security"];
  assert.deepEqual([...hrefs, ...STAFF_PAGES.map((p) => p.href)].sort(), before.map((s) => `/settings/${s}`).sort());
});
