import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 371: a plant PC key names the lines it serves. Mock project (offline web build, sample data): an old key is marked
 * "Opens every line" and tied in one step with its lines proposed; a new collector key must name a line; the plant PC fleet
 * and the connection wizard lead there. No sideways scroll at 390px, in English and Spanish.
 */
const KEYS = "/settings/api-keys";
const OLD = "Collector – Akron line 3 PC";
const row = (page: Page, name: string) => page.getByTestId("api-key-row").filter({ hasText: name });

test("an old key is marked, and tied with the lines it really sent for", async ({ page }) => {
  await page.goto(KEYS);
  await expect(row(page, OLD)).toContainText("Opens every line");
  await row(page, OLD).getByRole("button", { name: "Tie to lines" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("sent values for in the last 30 days");
  await expect(dialog.getByRole("checkbox", { checked: true })).toHaveCount(2);      // proposed, a person confirms
  await dialog.getByRole("button", { name: "Confirm lines" }).click();
  await expect(dialog).toBeHidden();
  await expect(row(page, OLD)).not.toContainText("Opens every line");
  await expect(row(page, OLD).getByRole("button", { name: "Change lines" })).toBeVisible();
});

test("a new collector key must name a line, and the line being connected is already ticked", async ({ page }) => {
  await page.goto(`${KEYS}?line=line-a2`);
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name").fill("Sample line PC");
  await expect(dialog.getByRole("checkbox", { name: "ingest:write" })).toBeChecked();
  const lines = dialog.getByRole("group", { name: "Lines" });
  await expect(lines.getByRole("checkbox", { checked: true })).toHaveCount(1);
  await lines.getByRole("checkbox", { checked: true }).uncheck();
  await expect(dialog.getByRole("button", { name: "Create key" })).toBeDisabled();
  await lines.getByRole("checkbox").first().check();
  await dialog.getByRole("button", { name: "Create key" }).click();
  await expect(dialog).toContainText("shown only once");
});

/** The link is on the second step of the wizard. */
const installStep = (page: Page) => page.getByRole("list", { name: "Steps" }).getByRole("button", { name: /Install and test/ }).click();

test("the plant PC fleet marks it, and its tie address opens the tie step", async ({ page }) => {
  await page.goto("/admin/collectors");
  await expect(page.getByRole("table", { name: "Collectors" }).getByText("Opens every line")).toBeVisible();
  // The sample viewer is Racklore staff, who see the mark only: the company's own admin gets the link (?tie=<key>).
  await page.goto(`${KEYS}?tie=0193c000-0000-7000-8000-000000000k01`);
  await expect(page.getByRole("dialog")).toContainText("sent values for in the last 30 days");
});

test("the connection wizard leads to a key for this line", async ({ page }) => {
  await page.goto("/settings/integrations/connections?id=conn-1");
  await installStep(page);
  await page.getByRole("link", { name: "Make a key for this line" }).click();
  await expect(page.getByRole("dialog").getByRole("group", { name: "Lines" }).getByRole("checkbox", { checked: true })).toHaveCount(1);
});

test("fits a phone, a tablet and a desk, in English and Spanish", async ({ page }) => {
  test.setTimeout(120_000);
  const pages = [["keys", KEYS], ["plant-pcs", "/admin/collectors"], ["connect", "/settings/integrations/connections?id=conn-1"]] as const;
  for (const lang of ["en", "es"]) {
    await page.addInitScript((l) => window.localStorage.setItem("rl.locale", l), lang);
    for (const [name, path] of pages) {
      for (const width of [390, 768, 1440]) {
        await page.setViewportSize({ width, height: 900 });
        await page.goto(path);
        await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
        await page.waitForLoadState("networkidle");
        if (name === "connect") await page.getByRole("list", { name: /Steps|Pasos/ }).getByRole("button").nth(1).click();
        expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `${path} ${lang} ${width}`).toBeLessThanOrEqual(0);
        if (process.env.SHOTS) await page.screenshot({ path: `../../docs/screenshots/371/${name}-${lang}-${width}.png`, fullPage: true, style: "nextjs-portal { display: none }" });
      }
    }
  }
});
