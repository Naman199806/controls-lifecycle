// Brief 143: before/after screenshots of every page in docs/page-audit.md, at 1440x900 and 390x844 (mock mode).
// Usage: node audit/shots-143.mjs <before|after> [baseURL]   (run from tests/browser with the web app on baseURL)
import { chromium } from "@playwright/test";
import { mkdirSync } from "node:fs";

const [, , phase = "after", base = "http://localhost:3100"] = process.argv;
const PAGES = [
  ["home", "/"], ["stops", "/incidents"], ["my-work", "/my-work"], ["review", "/review"], ["results", "/settings/plan"],
  ["lines", "/lines"],
  ["line-overview", "/lines/line-a1"], ["line-equipment", "/lines/line-a1/equipment"], ["line-work", "/lines/line-a1/work"],
  ["line-kpis", "/lines/line-a1/kpis"], ["line-projects", "/lines/line-a1/projects"], ["line-changes", "/lines/line-a1/changes"],
  ["line-main", "/lines/line-a1/hub"], ["line-pm", "/lines/line-a1/pm"], ["line-live", "/lines/line-a1/live"], ["line-shift", "/lines/line-a1/shift"],
  ["machine-now", "/machines/mach-filler"], ["machine-parts", "/machines/mach-filler/parts"], ["machine-devices", "/machines/mach-filler/devices"],
  ["machine-manuals", "/machines/mach-filler/manuals"], ["machine-history", "/machines/mach-filler/history"],
  ["machine-troubleshoot", "/machines/mach-filler/troubleshoot"], ["stop-record", "/incidents/inc-demo-open"],
];
const dir = `../../docs/screenshots/143/${phase}`;
mkdirSync(dir, { recursive: true });
const browser = await chromium.launch();
for (const [w, h] of [[1440, 900], [390, 844]]) {
  const page = await browser.newPage({ viewport: { width: w, height: h } });
  for (const [name, path] of PAGES) {
    const res = await page.goto(base + path, { waitUntil: "networkidle" }).catch(() => null);
    if (!res || res.status() >= 400) { console.log(`skip ${path} (${res?.status() ?? "error"})`); continue; }
    await page.waitForTimeout(900);
    await page.screenshot({ path: `${dir}/${name}-${w}.png`, fullPage: false });
  }
  await page.close();
}
await browser.close();
console.log("done", dir);
