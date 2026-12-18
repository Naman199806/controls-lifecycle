import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { join } from "node:path";
import { countByRule, scan, sourceFiles } from "./design-rules.mjs";

const rules = (src) => scan(src).map((v) => v.rule);

test("flags each tell", () => {
  assert.deepEqual(rules('<p className="text-[#e8890c]">x</p>'), ["hex-colour"]);
  assert.deepEqual(rules('const c = "#e8890c";'), ["hex-colour"]);
  assert.deepEqual(rules('const c = "#fff";'), ["hex-colour"]);
  assert.deepEqual(rules('<div className="p-[13px] mt-2" />'), ["arbitrary-value"]);
  assert.deepEqual(rules('<div className="gap-[0.7rem] -mt-[3px]" />'), ["arbitrary-value", "arbitrary-value"]);
  assert.deepEqual(rules('<p className="text-[15px]">'), ["off-scale-font"]);
  assert.deepEqual(rules('<p className="text-3xl font-bold">'), ["off-scale-font"]);
  assert.deepEqual(rules("<p>Saved 🎉</p>"), ["emoji"]);
  assert.deepEqual(rules('<div className="bg-gradient-to-r from-a to-b" />'), ["gradient"]);
  assert.deepEqual(rules('<div style={{ background: "linear-gradient(red, blue)" }} />'), ["gradient"]);
  assert.deepEqual(rules('<h3 className="text-xs uppercase tracking-wide">'), ["uppercase-tracked"]);
});

test("passes clean system code", () => {
  const ok = [
    '<div className="grid grid-cols-[1fr_auto] gap-3 p-4 text-sm text-ink-muted rounded-lg" />',   // layout templates are not spacing values
    '<a href="#section">Jump</a>',
    '<a href="/x#abc123">x</a>',
    "<p>✓ allowed · ✕ removed · ★ pinned</p>",
    '<span className="text-xs uppercase">PLC</span>',                                            // uppercase alone is fine
    "// text-[15px] in a comment",
    " * #e8890c in a doc block",
    '<p className="text-2xl font-semibold tabular-nums">',
  ];
  for (const src of ok) assert.deepEqual(rules(src), [], src);
});

test("reports line and column", () => {
  const [v] = scan('a\n  <p className="p-[13px]">');
  assert.equal(v.line, 2);
  assert.equal(v.rule, "arbitrary-value");
});

test("allowlist is a ratchet: every cap equals today's count, so fixes lower it and new violations fail", () => {
  const root = fileURLToPath(new URL("..", import.meta.url));
  const allow = JSON.parse(readFileSync(join(root, "eslint/allowlist.json"), "utf8")).files;
  const stale = [];
  for (const f of sourceFiles(root)) {
    const actual = countByRule(readFileSync(join(root, f), "utf8"));
    const cap = allow[f] ?? {};
    for (const r of new Set([...Object.keys(actual), ...Object.keys(cap)])) {
      if ((actual[r] ?? 0) !== (cap[r] ?? 0)) stale.push(`${f} ${r}: ${actual[r] ?? 0} found, cap ${cap[r] ?? 0}`);
    }
  }
  assert.deepEqual(stale, [], "run `node eslint/baseline.mjs` after FIXING violations; never to allow new ones");
});
