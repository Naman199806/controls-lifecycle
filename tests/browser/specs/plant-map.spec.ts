import { expect, test } from "@playwright/test";

/**
 * Brief 316: the plant map, mock project (offline web build, sample data). Every line on the floor plan, coloured and
 * worded by state and OEE, a click opens its line map, the portfolio links here, a plan is imported and confirmed, and
 * a phone gets the list.
 */
const URL = "/plants/plant-akron/map";
const map = "[data-plant-map]";
const STATES = /Running|Stopped|Faulted|Idle|No data/;

test.describe("plant map @ 1440", () => {
  test("draws the lines on the floor plan with state and OEE, and opens a line map", async ({ page }) => {
    await page.goto(URL);
    await expect(page.getByRole("heading", { name: "Plant map" })).toBeVisible();
    const lines = page.locator(`${map} [data-line]`);
    await expect(lines).toHaveCount(3);
    await expect(page.locator(`${map} [data-background] img`)).toBeVisible();
    for (let i = 0; i < 3; i++) {
      await expect(lines.nth(i)).toContainText(STATES);
      await expect(lines.nth(i)).toContainText("OEE");
    }
    await expect(page.locator(`${map} [data-line="line-a1"] [data-shape="machine"]`).first()).toBeAttached();
    await expect(page.locator(`${map} [data-scale-bar]`)).toContainText(" m");
    await expect(page.getByRole("list", { name: "Lines not on the plan" }).locator("[data-line]")).toHaveCount(1);
    await expect(page.getByText("worst machine")).toBeVisible();
    await expect(page.getByText("Sample data").first()).toBeVisible();
    await page.locator(`${map} [data-line="line-a1"]`).click();
    await expect(page).toHaveURL(/\/lines\/line-a1\/map$/);
  });

  test("the company view links here and you can switch plants", async ({ page }) => {
    await page.goto("/company/portfolio");
    await page.getByRole("link", { name: "Plant map" }).first().click();
    await expect(page).toHaveURL(/\/plants\/plant-akron\/map$/);
    await page.getByLabel("Plant", { exact: true }).filter({ visible: true }).selectOption("plant-toledo");
    await expect(page).toHaveURL(/\/plants\/plant-toledo\/map$/);
  });

  test("a floor plan is read, checked and saved", async ({ page }) => {
    await page.goto(URL);
    await page.getByLabel("Floor plan (DXF)").setInputFiles({ name: "plant.dxf", mimeType: "application/dxf", buffer: Buffer.from("0\nEOF\n") });
    await page.getByRole("button", { name: "Read drawing" }).click();
    const preview = page.getByTestId("plan-preview");
    await expect(preview).toContainText("80.0 m by 40.0 m");
    await preview.getByLabel("Line for Utilities and tool crib").selectOption("");
    await preview.getByRole("button", { name: "Save plan with 3 lines" }).click();
    await expect(preview).toBeHidden();
    await expect(page.locator(`${map} [data-line]`)).toHaveCount(3);
  });
});

// Brief 324: the plan is an image, which ignores "one pixel wide": its lines must still show on a laptop and a TV.
for (const [width, height] of [[1440, 900], [1920, 1080], [3840, 2160]]) {
  test(`the plan's lines are about a pixel wide at ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await page.goto(URL);
    const image = page.locator(`${map} [data-background] img`);
    await expect(image).toBeVisible();
    const onScreen = () => image.evaluate((el: HTMLImageElement) => {
      const svg = decodeURIComponent(el.src.slice(el.src.indexOf(",") + 1));
      const line = Number(/stroke-width:([\d.]+)px/.exec(svg)?.[1] ?? 0);
      return (line * el.getBoundingClientRect().width) / Number(/viewBox="0 0 ([\d.]+)/.exec(svg)![1]);
    });
    await expect.poll(onScreen).toBeGreaterThan(0.9);
    expect(await onScreen()).toBeLessThan(1.6);
    for (let i = 0; i < 4; i++) await page.getByRole("button", { name: "Zoom in" }).click();
    await expect.poll(onScreen).toBeLessThan(1.6);
    expect(await onScreen()).toBeGreaterThan(0.9);
  });
}

test.describe("plant map @ 390", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });

  test("a phone gets the list and nothing scrolls sideways", async ({ page }) => {
    await page.goto(URL);
    const list = page.getByRole("list", { name: "Lines of this plant" });
    await expect(list.locator("[data-line]")).toHaveCount(4);
    await expect(page.locator(map)).toHaveCount(0);
    for (const row of await list.getByRole("listitem").all()) await expect(row).toContainText(STATES);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
  });
});
