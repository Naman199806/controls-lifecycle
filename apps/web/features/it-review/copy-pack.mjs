// Copies docs/security into apps/web/public/trust-pack so the /trust page can offer the files for download (brief 276).
// Run before `next build`: `node features/it-review/copy-pack.mjs`. Only .md files; the folder is generated, not committed.
import { cpSync, mkdirSync, readdirSync, rmSync, statSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const from = join(here, "..", "..", "..", "..", "docs", "security");
const to = join(here, "..", "..", "public", "trust-pack");
rmSync(to, { recursive: true, force: true });
mkdirSync(to, { recursive: true });
function walk(dir, rel = "") {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) walk(p, join(rel, name));
    else if (name.endsWith(".md")) {
      mkdirSync(join(to, rel), { recursive: true });
      cpSync(p, join(to, rel, name));
    }
  }
}
walk(from);
console.log(`trust pack copied to ${to}`);
