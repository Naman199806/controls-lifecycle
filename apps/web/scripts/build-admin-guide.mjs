// Brief 288: writes docs/guides/admin.md from features/help/admin-guide.ts. Run: npm run guide
import { writeFileSync, mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
const { adminGuideMarkdown } = await import("../features/help/admin-guide.ts");
const out = fileURLToPath(new URL("../../../docs/guides/admin.md", import.meta.url));
mkdirSync(fileURLToPath(new URL("../../../docs/guides/img", import.meta.url)), { recursive: true });
writeFileSync(out, adminGuideMarkdown());
console.log("wrote", out);
