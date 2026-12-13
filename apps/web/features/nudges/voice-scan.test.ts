/** Brief 193: components must not use the phrases docs/voice.md bans. The list is read from the doc, so the doc and the
 *  check cannot drift apart. Comments are skipped; code identifiers like `aria-invalid` do not match (case-sensitive,
 *  whole phrases). */
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";

const WEB = process.cwd();
const DOC = join(WEB, "..", "..", "docs", "voice.md");

export function bannedPhrases(doc: string): string[] {
  const m = doc.match(/<!-- banned:start -->([\s\S]*?)<!-- banned:end -->/);
  if (!m) return [];
  return [...m[1].matchAll(/^- `([^`]+)`/gm)].map((x) => x[1]);
}

function* sources(dir: string): Generator<string> {
  for (const name of readdirSync(dir)) {
    if (name === "node_modules" || name.startsWith(".")) continue;
    const p = join(dir, name);
    if (statSync(p).isDirectory()) yield* sources(p);
    else if (/\.(tsx|ts)$/.test(name) && !/\.test\.ts$/.test(name) && !name.endsWith(".d.ts")) yield p;
  }
}

const isComment = (line: string) => /^\s*(\/\/|\/\*|\*)/.test(line);

test("docs/voice.md lists the banned phrases", () => {
  const list = bannedPhrases(readFileSync(DOC, "utf8"));
  for (const p of ["Oops", "Something went wrong", "Click here", "Invalid"]) assert.ok(list.includes(p), `${p} is missing from docs/voice.md`);
});

test("no component uses a banned phrase", () => {
  const banned = bannedPhrases(readFileSync(DOC, "utf8"));
  const hits: string[] = [];
  for (const root of ["app", "components", "features"]) {
    for (const file of sources(join(WEB, root))) {
      readFileSync(file, "utf8").split("\n").forEach((line, i) => {
        if (isComment(line)) return;
        for (const p of banned) {
          if (new RegExp(`(?<![\\w-])${p.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\w-])`).test(line)) hits.push(`${file.slice(WEB.length + 1)}:${i + 1}: "${p}"`);
        }
      });
    }
  }
  assert.deepEqual(hits, []);
});
