import { expect, test } from "@playwright/test";

/** Brief 248: the style guide renders every primitive in light and dark; density and focus behave. */
const PRIMITIVES = ["Button", "Badge", "Card", "PageHeader", "Tabs", "Menu", "Dialog", "Combobox", "Skeleton", "NextStep", "MetricCard"];

test("/design shows every primitive in light and dark with usage and do/don't", async ({ page }) => {
  await page.goto("/design");
  await expect(page.getByRole("heading", { name: "Design system", level: 1 })).toBeVisible();
  for (const name of PRIMITIVES) {
    const entry = page.locator(`[data-primitive="${name}"]`);
    await expect(entry, name).toHaveCount(1);
    await expect(entry.locator('[data-theme="light"]'), `${name} light`).toHaveCount(1);
    await expect(entry.locator('[data-theme="dark"]'), `${name} dark`).toHaveCount(1);
    await expect(entry.locator("pre code"), `${name} usage`).not.toBeEmpty();
    await expect(entry.getByText("Do.", { exact: false }).first()).toBeVisible();
    await expect(entry.getByText("Don't.", { exact: false }).first()).toBeVisible();
  }
});

test("dark panes really use the dark tokens", async ({ page }) => {
  await page.goto("/design");
  const bg = (theme: string) => page.locator(`[data-primitive="Card"] [data-theme="${theme}"]`).evaluate((el) => getComputedStyle(el).backgroundColor);
  expect(await bg("light")).not.toBe(await bg("dark"));
});

test("compact density tightens tables on a laptop and never on a phone", async ({ browser }) => {
  for (const [width, expected] of [[1440, "4px"], [390, "8px"]] as const) {
    const context = await browser.newContext({ viewport: { width, height: 900 } });
    await context.addInitScript(() => window.localStorage.setItem("cl.density.v1", "compact"));
    const page = await context.newPage();
    await page.goto("/plants");
    await expect(page.locator("[data-page-header]").first()).toBeVisible();
    await expect.poll(() => page.evaluate(() => document.documentElement.dataset.density)).toBe("compact");
    // A probe cell resolves --cell-y to pixels (the minifier may write the token as .25rem).
    const pad = await page.evaluate(() => {
      const probe = document.createElement("td");
      probe.className = "cell-y";
      document.body.append(probe);
      const v = getComputedStyle(probe).paddingTop;
      probe.remove();
      return v;
    });
    expect(pad, `${width}px`).toBe(expected);
    await context.close();
  }
});

test("the /design density switch tightens the specimen table", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/design");
  const th = page.locator("#table th").first();
  const before = await th.evaluate((el) => getComputedStyle(el).paddingTop);
  await page.getByRole("button", { name: /density/i }).click();
  await expect.poll(() => th.evaluate((el) => getComputedStyle(el).paddingTop)).not.toBe(before);
});

test("focus is visible on keyboard and motion respects reduced-motion", async ({ browser }) => {
  const context = await browser.newContext({ reducedMotion: "reduce", viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  await page.goto("/design");
  await expect(page.getByRole("heading", { name: "Design system", level: 1 })).toBeVisible();   // Tab before the page is up lands on <body>
  await page.keyboard.press("Tab");
  await page.keyboard.press("Tab");
  const ring = await page.evaluate(() => {
    const el = document.activeElement as HTMLElement;
    const s = getComputedStyle(el);
    return { outline: s.outlineStyle, width: parseFloat(s.outlineWidth), shadow: s.boxShadow };
  });
  expect(ring.outline !== "none" || ring.shadow !== "none").toBe(true);
  const dur = await page.getByRole("button", { name: "Upload file" }).first().evaluate((el) => getComputedStyle(el).transitionDuration);
  expect(parseFloat(dur)).toBeLessThan(0.01);
  await context.close();
});
