/**
 * Brief 248: the design "tells" (brief 209) as lint. One text scanner, used by the ESLint rule (lint in CI) and by
 * baseline.mjs / design-rules.test.mjs. Rules:
 *   hex-colour        raw #rrggbb in code; use a token (bg-accent, text-ink-muted)
 *   arbitrary-value   p-[13px], gap-[7px], rounded-[10px]: use a step of the scale
 *   off-scale-font    text-[15px], text-3xl and up: use the six type steps (text-xs ... text-2xl)
 *   emoji             emoji in UI text: use an icon or words
 *   gradient          gradients of any kind
 *   uppercase-tracked uppercase with tracking-*: sentence case labels
 * Existing violations are capped per file in allowlist.json (dated note there). The cap only goes down.
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative, sep } from "node:path";

export const RULES = ["hex-colour", "arbitrary-value", "off-scale-font", "emoji", "gradient", "uppercase-tracked"];

const HEX = /(?<![\w&#/])#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6})\b|["'`]#[0-9a-fA-F]{3,4}["'`]/g;
const ARB = /(?<![\w-])-?(?:[mp][trblxyse]?|gap(?:-[xy])?|space-[xy]|inset(?:-[xy])?|top|left|right|bottom|size|w|h|min-[wh]|max-[wh]|rounded(?:-[a-z]{1,2})?|leading|tracking|z)-\[[^\]\s]*\d[^\]\s]*\]/g;
const FONT = /(?<![\w-])text-(?:\[\d[^\]]*\]|[3-9]xl)(?![\w-])/g;
const EMOJI = /[\p{Emoji_Presentation}\u{2728}\u{2B50}\u{26A0}\u{2764}\u{2705}\u{FE0F}]/gu;
const GRADIENT = /(?<![\w-])(?:bg-gradient-|bg-(?:linear|radial|conic)-|(?:linear|radial|conic)-gradient\()/g;

/** @returns {Array<{rule: string, line: number, column: number, text: string}>} */
export function scan(source) {
  const out = [];
  const lines = source.split(/\r?\n/);
  let inBlock = false;
  lines.forEach((raw, i) => {
    let line = raw;
    if (inBlock) { const end = line.indexOf("*/"); if (end < 0) return; line = line.slice(end + 2); inBlock = false; }
    line = line.replace(/\/\*.*?\*\//g, "");
    const open = line.indexOf("/*");
    if (open >= 0) { line = line.slice(0, open); inBlock = true; }
    if (/^\s*(\/\/|\*)/.test(line)) return;
    line = line.replace(/(^|\s)\/\/\s.*$/, "$1");
    const add = (rule, re) => { for (const m of line.matchAll(re)) out.push({ rule, line: i + 1, column: m.index + 1, text: m[0] }); };
    add("hex-colour", HEX); add("arbitrary-value", ARB); add("off-scale-font", FONT); add("emoji", EMOJI); add("gradient", GRADIENT);
    if (/\buppercase\b/.test(line) && /\btracking-(?:wide|wider|widest|\[)/.test(line)) {
      out.push({ rule: "uppercase-tracked", line: i + 1, column: line.indexOf("uppercase") + 1, text: "uppercase tracking" });
    }
  });
  return out;
}

const SKIP_DIRS = new Set(["node_modules", ".next", "eslint", "public", "e2e"]);
/** Files the rule covers: UI source, not tests. The style guide shows its "don't" examples as strings, so it is scanned like the rest. */
export function sourceFiles(root) {
  const files = [];
  (function walk(dir) {
    for (const name of readdirSync(dir)) {
      if (SKIP_DIRS.has(name)) continue;
      const full = join(dir, name);
      if (statSync(full).isDirectory()) { if (["app", "components", "features"].includes(relative(root, dir).split(sep)[0]) || dir === root) walk(full); continue; }
      if (/\.tsx$/.test(name) && !/\.(test|spec)\./.test(name)) files.push(full);
    }
  })(root);
  return files.map((f) => relative(root, f).split(sep).join("/"));
}

export function countByRule(source) {
  const c = {};
  for (const v of scan(source)) c[v.rule] = (c[v.rule] ?? 0) + 1;
  return c;
}

export function loadAllowlist(path) {
  try { return JSON.parse(readFileSync(path, "utf8")).files ?? {}; } catch { return {}; }
}

const messages = {
  "hex-colour": "Raw hex colour. Use a colour token (bg-accent, text-ink-muted, border-line).",
  "arbitrary-value": "Arbitrary Tailwind value. Use a step of the 4-pt scale (p-3, gap-2, rounded-md).",
  "off-scale-font": "Off-scale font size. Use text-xs, text-sm, text-base, text-lg, text-xl or text-2xl.",
  emoji: "Emoji in UI text. Use an icon or plain words.",
  gradient: "Gradients are not part of the system. Use a flat token colour.",
  "uppercase-tracked": "Uppercase tracked label. Write labels in sentence case.",
};

/** ESLint plugin: `racklore/design` reports every violation beyond the file's allowlist cap. */
export function createPlugin(allowlistPath) {
  const allow = loadAllowlist(allowlistPath);
  return {
    rules: {
      design: {
        meta: { type: "problem", schema: [] },
        create(context) {
          const file = context.filename.split(sep).join("/");
          const key = Object.keys(allow).find((k) => file.endsWith("/" + k) || file === k);
          const caps = (key && allow[key]) || {};
          return {
            Program() {
              const seen = {};
              for (const v of scan(context.sourceCode.text)) {
                seen[v.rule] = (seen[v.rule] ?? 0) + 1;
                if (seen[v.rule] <= (caps[v.rule] ?? 0)) continue;
                context.report({ loc: { line: v.line, column: v.column - 1 }, message: `${messages[v.rule]} (${v.text.trim()})` });
              }
            },
          };
        },
      },
    },
  };
}
