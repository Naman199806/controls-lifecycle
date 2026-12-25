/**
 * Brief 248: colour roles meet WCAG AA in light and dark. Reads the real tokens from app/globals.css, so a
 * token edit that breaks contrast fails here. Text pairs need 4.5:1, UI edges (focus ring, status dots) 3:1.
 */
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const css = readFileSync(new URL("../../app/globals.css", import.meta.url), "utf8");

function block(selector: string): Record<string, string> {
  const out: Record<string, string> = {};
  // every `selector { ... }` block (a file can have several @theme blocks)
  const re = new RegExp(`${selector.replace(/[[\]"=.]/g, "\\$&")}\\s*\\{([^}]*)\\}`, "g");
  for (const m of css.matchAll(re)) for (const d of m[1].matchAll(/--color-([a-z-]+):\s*([^;]+);/g)) out[d[1]] = d[2].trim();
  return out;
}
const light = block("@theme");
const dark = { ...light, ...block('[data-theme="dark"]') };
const high = { ...light, ...block('[data-theme="contrast"]') };

function resolve(theme: Record<string, string>, name: string): string {
  let v = theme[name];
  assert.ok(v, `token --color-${name} is missing`);
  for (let i = 0; i < 5; i++) {
    const ref = /^var\(--color-([a-z-]+)\)$/.exec(v);
    if (!ref) break;
    v = theme[ref[1]];
  }
  assert.match(v, /^#[0-9a-f]{6}$/i, `--color-${name} must resolve to a 6-digit hex, got ${v}`);
  return v;
}
function lum(hex: string) {
  const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((x) => (x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
}
export function contrast(a: string, b: string) {
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

const TEXT: Array<[string, string]> = [
  ["ink", "canvas"], ["ink", "surface"], ["ink", "surface-sunken"],
  ["ink-muted", "canvas"], ["ink-muted", "surface"], ["ink-muted", "surface-sunken"],
  ["ink-faint", "surface"], ["ink-faint", "surface-sunken"], ["ink-faint", "canvas"],
  ["accent-ink", "accent"], ["accent-strong", "accent-soft"], ["accent-strong", "surface"],
  ["sidebar-ink", "sidebar"], ["sidebar-ink", "sidebar-active"],
  ["danger", "surface"], ["danger", "danger-soft"], ["success", "success-soft"], ["info", "info-soft"],
  ["status-running", "status-running-soft"], ["status-stopped", "status-stopped-soft"], ["status-idle", "status-idle-soft"],
  ["status-warning", "status-warning-soft"], ["status-unknown", "status-unknown-soft"],
  ["status-active", "status-active-soft"], ["status-mature", "status-mature-soft"], ["status-eol", "status-eol-soft"],
  ["status-discontinued", "status-discontinued-soft"],
];
const EDGES: Array<[string, string]> = [
  ["focus", "surface"], ["focus", "canvas"], ["focus", "surface-sunken"], ["line-strong", "surface"],
  ["status-running", "surface"], ["status-stopped", "surface"], ["status-idle", "surface"],
  ["status-warning", "surface"], ["status-unknown", "surface"],
];

for (const [name, theme] of [["light", light], ["dark", dark]] as const) {
  test(`${name}: text roles reach 4.5:1`, () => {
    const bad = TEXT.map(([fg, bg]) => [fg, bg, contrast(resolve(theme, fg), resolve(theme, bg))] as const)
      .filter(([, , r]) => r < 4.5).map(([fg, bg, r]) => `${fg} on ${bg} = ${r.toFixed(2)}`);
    assert.deepEqual(bad, []);
  });
  test(`${name}: focus ring, status dots and strong borders reach 3:1`, () => {
    const bad = EDGES.map(([fg, bg]) => [fg, bg, contrast(resolve(theme, fg), resolve(theme, bg))] as const)
      .filter(([, , r]) => r < 3).map(([fg, bg, r]) => `${fg} on ${bg} = ${r.toFixed(2)}`);
    assert.deepEqual(bad, []);
  });
}

test("high contrast (floor TV): text roles reach 7:1", () => {
  const bad = TEXT.filter(([fg]) => !fg.startsWith("status-") || /unknown|eol|active|mature|discontinued/.test(fg))
    .map(([fg, bg]) => [fg, bg, contrast(resolve(high, fg), resolve(high, bg))] as const)
    .filter(([, , r]) => r < 7).map(([fg, bg, r]) => `${fg} on ${bg} = ${r.toFixed(2)}`);
  assert.deepEqual(bad, []);
});

test("every status colour role has a soft partner in both themes", () => {
  for (const role of ["running", "stopped", "idle", "warning", "unknown"]) {
    for (const theme of [light, dark]) { resolve(theme, `status-${role}`); resolve(theme, `status-${role}-soft`); }
  }
});
