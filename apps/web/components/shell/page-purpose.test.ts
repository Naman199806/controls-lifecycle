import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { PUBLIC_FOLDERS } from "./nav-items";
import { PURPOSE_PREFIXES, purposeFor } from "./page-purpose";

test("every sidebar-reachable top-level folder has a one-line purpose that names who it is for", () => {
  const app = fileURLToPath(new URL("../../app", import.meta.url));
  const folders = readdirSync(app).filter((n) => statSync(join(app, n)).isDirectory() && !/^[(_]/.test(n));
  const missing = folders.filter((f) => !PUBLIC_FOLDERS.includes(f) || ["me", "workspace", "onboard"].includes(f)).filter((f) => !purposeFor(`/${f}`));
  assert.deepEqual(missing, [], `add a line to page-purpose.ts for: ${missing.join(", ")}`);
  for (const p of PURPOSE_PREFIXES) {
    const line = purposeFor(p)!;
    assert.match(line, /\bFor\b/, `${p}: say who it is for`);
    assert.ok(line.length < 140, `${p}: one line`);
  }
});

test("longest prefix wins; home and unknown pages have none", () => {
  assert.match(purposeFor("/lines/line-a1/pm")!, /Plants and lines/);
  assert.match(purposeFor("/me/alerts")!, /on call/);
  assert.equal(purposeFor("/"), null);
  assert.equal(purposeFor("/linesX"), null);
});
