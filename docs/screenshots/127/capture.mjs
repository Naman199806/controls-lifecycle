// Browser check of /try at 1440 and 390 (brief 127). Usage: node capture.mjs http://localhost:3127 <outdir>
// Needs playwright-core (tests/browser/node_modules) and a local Chrome. Offline mode: no API configured.
import { createRequire } from "node:module";
const require = createRequire(new URL("../../../tests/browser/package.json", import.meta.url));
const { chromium } = require("playwright-core");
const [base, out] = [process.argv[2], process.argv[3]];
const browser = await chromium.launch({ channel: "chrome" });
let failed = false;
for (const [name, width, height] of [["1440", 1440, 900], ["390", 390, 844]]) {
  const page = await (await browser.newContext({ viewport: { width, height } })).newPage();
  await page.goto(`${base}/try`);
  await page.screenshot({ path: `${out}/try-${name}-start.png` });
  await page.getByRole("button", { name: "Open the sandbox" }).click();
  await page.getByRole("timer").waitFor();
  await page.getByText("F004").first().waitFor();
  await page.screenshot({ path: `${out}/try-${name}-fault.png`, fullPage: true });
  await page.getByRole("button", { name: /Next: The fix/ }).click();
  await page.getByText("page 112").waitFor();
  await page.getByRole("button", { name: /Next: No spare/ }).click();
  await page.getByText("0 on hand").first().waitFor();
  await page.screenshot({ path: `${out}/try-${name}-no-spare.png`, fullPage: true });
  await page.getByRole("button", { name: /Next: The cockpit/ }).click();
  await page.getByText("Cleaned up for you").waitFor();
  await page.getByLabel("Your question").fill("Why did Drive 3 fault?");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await page.getByRole("status").filter({ hasText: "UnderVoltage" }).waitFor();
  await page.screenshot({ path: `${out}/try-${name}-cockpit.png`, fullPage: true });
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  console.log(name, overflow ? "HORIZONTAL OVERFLOW" : "ok");
  if (overflow) failed = true;
}
await browser.close();
process.exit(failed ? 1 : 0);
