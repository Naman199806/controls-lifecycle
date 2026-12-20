// Regenerate the API types to a temp file and fail if lib/api/schema.d.ts differs.
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const norm = (s) => s.replace(/\r\n/g, "\n");
const dir = mkdtempSync(join(tmpdir(), "api-types-"));
const out = join(dir, "schema.d.ts");
try {
  execFileSync("npx", ["openapi-typescript", "../../contracts/openapi.json", "-o", out], { stdio: "inherit", shell: true });
  if (norm(readFileSync(out, "utf8")) !== norm(readFileSync("lib/api/schema.d.ts", "utf8"))) {
    console.error("lib/api/schema.d.ts is stale. Run from the repo root: python scripts/export_openapi.py && (cd apps/web && npm run gen:api)");
    process.exit(1);
  }
  console.log("lib/api/schema.d.ts is up to date");
} finally {
  rmSync(dir, { recursive: true, force: true });
}
