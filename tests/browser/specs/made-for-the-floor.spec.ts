import { expect, test, type Page } from "@playwright/test";
import { quiet } from "./settle";

/**
 * Brief 251, mock mode: glove targets on the floor pages, the sunlight theme, the line-side screen at TV sizes,
 * the screen token being read-only, and the offline queue count. Screenshots go to the test report (phone and TV sizes).
 */
const FLOOR_PAGES = ["/floor", "/floor/stops", "/floor/rounds", "/floor/changeover"];

async function smallTargets(page: Page) {
  return page.evaluate(() => {
    const sel = "button, a[href], select, textarea, input:not([type=hidden]):not([type=file]):not([type=checkbox]):not([type=radio]), [role=button]";
    const bad: string[] = [];
    for (const el of Array.from(document.querySelectorAll<HTMLElement>(sel))) {
      if (!el.closest("[data-floor-glove='on']")) continue;
      const r = el.getBoundingClientRect();
      const st = getComputedStyle(el);
      if (r.width === 0 || r.height === 0 || st.visibility === "hidden" || el.closest("[hidden],[aria-hidden=true]")) continue;
      if (el.matches(".sr-only") || el.closest(".sr-only")) continue;
      if (r.height + 0.5 < 56 || r.width + 0.5 < 56) bad.push(`${el.tagName.toLowerCase()} "${(el.textContent ?? el.getAttribute("aria-label") ?? "").trim().slice(0, 30)}" ${Math.round(r.width)}x${Math.round(r.height)}`);
    }
    return bad;
  });
}

test.describe("made for the floor: glove mode", () => {
  for (const path of FLOOR_PAGES) {
    test(`${path}: every target is at least 56 px at 390 px wide`, async ({ page }, info) => {
      await page.setViewportSize({ width: 390, height: 844 });
      await page.goto(path);
      await page.waitForLoadState("networkidle");
      expect(await smallTargets(page)).toEqual([]);
      await info.attach(`phone ${path}`, { body: await page.screenshot(), contentType: "image/png" });
    });
  }

  test("the three floor tasks sit in a dock at the bottom of the phone", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/floor");
    const dock = page.getByTestId("thumb-dock");
    await expect(dock).toBeVisible();
    const box = (await dock.boundingBox())!;
    expect(box.y + box.height).toBeGreaterThanOrEqual(844 - 20);   // a classic scrollbar can take a few px off the bottom edge
    for (const id of ["dock-stop", "dock-round", "dock-changeover"]) await expect(page.getByTestId(id)).toBeVisible();
  });
});

test.describe("made for the floor: sunlight theme", () => {
  test("text and status colours are at least 7:1 and status keeps its shape", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/floor");
    await page.getByTestId("contrast-toggle").click();
    await expect(page.locator("[data-floor-contrast='on']")).toHaveCount(1);
    const ratios = await page.evaluate(() => {
      const root = document.querySelector("[data-floor-contrast='on']")!;
      const cs = getComputedStyle(root);
      const lum = (hex: string) => { let h = hex.trim().replace("#", ""); if (h.length === 3) h = h.split("").map((c) => c + c).join(""); const n = parseInt(h, 16); return [16, 8, 0].map((s, i) => { const c = ((n >> s) & 255) / 255; const l = c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; return l * [0.2126, 0.7152, 0.0722][i]; }).reduce((a, b) => a + b); };
      const ratio = (a: string, b: string) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
      const v = (n: string) => cs.getPropertyValue(`--color-${n}`);
      return [ratio(v("ink"), v("canvas")), ratio(v("ink-muted"), v("canvas")), ratio(v("danger"), v("surface")), ratio(v("success"), v("surface")), ratio(v("accent-ink"), v("accent"))];
    });
    for (const r of ratios) expect(r).toBeGreaterThanOrEqual(7);
  });
});

for (const size of [{ width: 1920, height: 1080 }, { width: 1280, height: 800 }]) {
  test.describe(`line-side screen at ${size.width}x${size.height}`, () => {
    test.use({ viewport: size });

    test("shows stripe, output, downtime, current stop and next changeover with 48 px+ numbers, no chrome", async ({ page }, info) => {
      await page.goto("/screen/line-4?t=emb_samplescreentoken01");
      await expect(page.getByTestId("line-screen")).toBeVisible();
      await expect(page.getByTestId("andon-stripe")).toContainText("STOPPED");
      for (const id of ["tile-output", "tile-downtime", "tile-changeover", "current-stop", "stop-timer"]) await expect(page.getByTestId(id)).toBeVisible();
      const sizes = await page.locator("[data-main-number]").evaluateAll((els) => els.map((e) => parseFloat(getComputedStyle(e).fontSize)));
      expect(sizes.length).toBeGreaterThanOrEqual(3);
      for (const s of sizes) expect(s).toBeGreaterThanOrEqual(48);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(size.width + 1);
      expect(await page.getByTestId("line-screen").locator("a, button, input, select, textarea, nav, aside").count()).toBe(0);
      expect(page.url()).not.toContain("emb_");                    // the token is taken out of the address bar
      await info.attach(`tv ${size.width}`, { body: await page.screenshot(), contentType: "image/png" });
    });
  });
}

test.describe("line-side screen token", () => {
  test("sign-in sends only reads and the page has nothing to press", async ({ page }) => {
    const writes: string[] = [];
    page.on("request", (r) => { if (!["GET", "HEAD", "OPTIONS"].includes(r.method()) && !r.url().includes("/_next/")) writes.push(`${r.method()} ${r.url()}`); });
    await page.goto("/screen/line-4?t=emb_samplescreentoken01");
    await expect(page.getByTestId("line-screen")).toBeVisible();
    await quiet(page);
    expect(writes).toEqual([]);
    await page.reload();                                            // remembered on this screen
    await expect(page.getByTestId("line-screen")).toBeVisible();
  });
});

test.describe("made for the floor: offline honesty", () => {
  test("offline says so, counts what waits and says it is saved on the phone only", async ({ page, context }) => {
    await page.addInitScript(() => { try { window.localStorage.removeItem("racklore.floor.outbox.v1"); } catch { /* none */ } });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/floor");
    await page.evaluate(async () => { await navigator.serviceWorker?.ready; });
    await context.setOffline(true);
    await expect(page.getByTestId("offline-banner")).toContainText("No signal");
    await page.getByRole("button", { name: "New ticket with photo", exact: true }).click();
    await page.getByLabel("What is wrong?").fill("Offline jam at the capper");
    await page.getByRole("button", { name: "Save ticket" }).click();
    await expect(page.getByTestId("waiting-count")).toContainText("1 waiting to send");
    await expect(page.getByTestId("offline-banner")).toContainText("Saved on this phone only");
    await context.setOffline(false);
    await expect(page.getByTestId("offline-banner")).toHaveCount(0, { timeout: 20_000 });
  });
});
