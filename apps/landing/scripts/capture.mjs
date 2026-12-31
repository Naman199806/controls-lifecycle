// Takes the site's product pictures from the app in sample mode, into docs/screenshots/site.
//   cd apps/web && npm run build && npx next start -p 3111
//   node apps/landing/scripts/capture.mjs [name ...]      then: python apps/landing/scripts/build_images.py
// The sample line of the site itself (brief 387), walked through at 390, 768 and 1440; fails on a console error,
// a page wider than the screen or a step that does not come:
//   py -3.12 -m http.server 8058 --directory apps/landing
//   node apps/landing/scripts/capture.mjs line-demo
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
if (only.includes("line-demo")) for (const width of [390, 768, 1440]) await lineDemo(width);
await browser.close();

async function lineDemo(width) {
  const phone = width < 600;
  const context = await browser.newContext({ viewport: { width, height: phone ? 844 : 900 }, hasTouch: phone, isMobile: phone, deviceScaleFactor: 1 });
  const page = await context.newPage();
  const problems = [];
  page.on("console", (m) => { if (m.type() === "error") problems.push(m.text()); });
  page.on("pageerror", (e) => problems.push(e.message));
  const must = (ok, what) => { if (!ok) problems.push(what); };
  const demo = page.locator(".line-demo"), heading = demo.locator(".ld-panel h3");
  const at = (text) => heading.filter({ hasText: text }).waitFor({ timeout: 20000 });
  const narrow = () => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
  const shot = async (name) => {
    must(await narrow(), `wider than the screen at "${name}"`);
    await page.evaluate(() => { document.querySelector(".site-header").style.position = "static"; });   // not over the picture
    await page.locator("#overview").screenshot({ path: `${out}line-demo-${name}-${width}.png` });
  };
  await page.goto("http://localhost:8058/");
  await page.locator("#overview").scrollIntoViewIfNeeded();
  await demo.waitFor();
  await at("Stops that need a reason");
  await page.waitForTimeout(2500);
  await shot("stop");
  const filler = demo.getByRole("button", { name: "Filler, stopped. Open the stop" });
  await (phone ? filler.tap() : filler.click());
  await at("Still stopped");
  must(await heading.evaluate((el) => el === document.activeElement), "the new step has no focus");
  await demo.getByRole("button", { name: "Confirm: Jam at infeed" }).press("Enter");
  await at("Last time this happened");
  await shot("fix");
  await demo.getByRole("button", { name: "Fixed. Save the fix" }).press("Enter");
  await at("Running again");
  const lost = await demo.locator(".ld-lost strong").innerText();
  await page.waitForTimeout(1500);
  must(lost === await demo.locator(".ld-lost strong").innerText(), "minutes still counting while running");
  await at("Last time this happened");
  await demo.getByRole("button", { name: "Fixed. Save the fix" }).click();
  await at("Solved once");
  must(await demo.getByRole("link", { name: "Join the waitlist" }).isVisible(), "no waitlist link at the end");
  await shot("done");
  await demo.getByRole("button", { name: "Play it again" }).click();
  await demo.getByRole("button", { name: "Pause" }).click();
  must(await demo.getAttribute("data-moving") === "no", "moving while paused");
  await demo.getByRole("button", { name: "Play" }).click();
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  await page.waitForTimeout(500);
  must(await demo.getAttribute("data-moving") === "no", "moving off screen");
  await context.close();

  const still = await (await browser.newContext({ viewport: { width, height: 900 }, reducedMotion: "reduce" })).newPage();
  await still.goto("http://localhost:8058/");
  await still.locator("#overview").scrollIntoViewIfNeeded();
  await still.waitForTimeout(800);
  must(await still.locator(".line-demo").count() === 0 && await still.locator("#overview .line-shot img").isVisible(), "reduced motion lost the picture");
  await still.context().close();

  console.log(width, problems.length ? problems : "ok");
  if (problems.length) process.exitCode = 1;
}
