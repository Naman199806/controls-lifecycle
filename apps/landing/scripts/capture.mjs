// Takes the site's product pictures from the app in sample mode, into docs/screenshots/site.
//   cd apps/web && npm run build && npx next start -p 3111
//   node apps/landing/scripts/capture.mjs [name ...]      then: python apps/landing/scripts/build_images.py
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
const root = new URL("../../../", import.meta.url);
const { chromium } = createRequire(new URL("tests/browser/package.json", root))("@playwright/test");
const out = fileURLToPath(new URL("docs/screenshots/site/", root));
const only = process.argv.slice(2);
const PAGES = [
  ["line-3d", "/floor?v=tv&l=line-a1&sample=30", { width: 1600, height: 1000 }, 1.25, 9000],
  ["live", "/lines/line-a1/live", { width: 1280, height: 860 }, 1.5, 3500],
  ["losses", "/lines/line-a1/kpis", { width: 1280, height: 1300 }, 1.5, 3500],
  ["handover", "/lines/line-a1/handover", { width: 1280, height: 1100 }, 1.5, 3500],
  ["ideas", "/lines/line-a1/proposals", { width: 1280, height: 1500 }, 1.5, 3500],
  ["spares", "/spares", { width: 1280, height: 1100 }, 1.5, 3500],
  ["stop-phone", "/floor/stops?l=line-a1", { width: 390, height: 780 }, 2, 3500],
  ["stop-phone-es", "/floor/stops?l=line-a1", { width: 390, height: 780 }, 2, 3500],
];
const browser = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
for (const [name, path, viewport, deviceScaleFactor, wait] of PAGES) {
  if (only.length && !only.includes(name)) continue;
  const page = await (await browser.newContext({ viewport, deviceScaleFactor, reducedMotion: "reduce", colorScheme: "light" })).newPage();
  if (name.endsWith("-es")) {
    await page.goto("http://localhost:3111/floor");
    await page.getByText("Español", { exact: true }).click();
  }
  await page.goto(`http://localhost:3111${path}`);
  await page.waitForTimeout(wait);
  await page.screenshot({ path: `${out}${name}.png` });
}
await browser.close();
