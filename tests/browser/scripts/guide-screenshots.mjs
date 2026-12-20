// Brief 288: takes the screenshot for each step of the admin guide (docs/guides/img/<step id>.png) from the sample
// (mock) build, so the guide never shows a customer's data. Start the mock web app first, then from tests/browser:
//   BASE_URL=http://localhost:3100 node --import ../../apps/web/scripts/ts-resolve.mjs scripts/guide-screenshots.mjs
import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { chromium } from "@playwright/test";

const { ADMIN_GUIDE } = await import("../../../apps/web/features/help/admin-guide.ts");
const base = process.env.BASE_URL ?? "http://localhost:3100";
const out = fileURLToPath(new URL("../../../docs/guides/img/", import.meta.url));
mkdirSync(out, { recursive: true });

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
for (const s of ADMIN_GUIDE) {
  await page.goto(base + s.href, { waitUntil: "load" });
  await page.locator("h1").first().waitFor();
  await page.waitForLoadState("networkidle");
  await page.screenshot({ path: `${out}${s.id}.png` });
  console.log("saved", s.id);
}
await browser.close();
