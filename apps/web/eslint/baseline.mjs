// Brief 248: regenerate eslint/allowlist.json from today's violations. Run only to LOWER caps after fixing files:
//   node eslint/baseline.mjs
// Adding violations to the allowlist is not allowed; fix them or use a token.
import { writeFileSync } from "node:fs";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { join } from "node:path";
import { countByRule, sourceFiles } from "./design-rules.mjs";

const root = fileURLToPath(new URL("..", import.meta.url));
const files = {};
for (const f of sourceFiles(root)) {
  const c = countByRule(readFileSync(join(root, f), "utf8"));
  if (Object.keys(c).length) files[f] = c;
}
const out = {
  note: "Brief 248, baseline 2026-12-17: existing violations, capped per file and rule. Caps only go down (design-rules.test.mjs fails when a cap is higher than the count). Do not add entries; fix the file or use a token.",
  files,
};
writeFileSync(join(root, "eslint/allowlist.json"), JSON.stringify(out, null, 2) + "\n");
console.log(`${Object.keys(files).length} files with allowlisted violations`);
