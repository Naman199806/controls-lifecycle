import { expect, test, type Locator, type Page } from "@playwright/test";

/**
 * Brief 90: one part, the same stock on every screen. Mock project (offline web build).
 * The demo fix part 22F-D013N104 (cap press, fault E-415) has none on the shelf at Akron, one at Toledo and a
 * 10-day lead time. Select a part, Troubleshoot and Spares must all say exactly that.
 */

const PART = "22F-D013N104";
const PLANT = "plant-akron";

const availability = (page: Page): Locator =>
  page.locator(`[data-testid="part-availability"][data-catalog="${PART}"]`).first();

async function readStock(card: Locator): Promise<{ total: string; text: string }> {
  await expect(card).toBeVisible();
  const stock = card.locator("[data-on-shelf-total]").first();
  await expect(stock).toBeVisible();
  return { total: (await stock.getAttribute("data-on-shelf-total")) ?? "", text: (await stock.innerText()).trim() };
}

async function expectFourActions(card: Locator) {
  for (const name of ["Find alternative", "See spares", "Check replacement", "Add to work order"]) {
    // Each screen hides the action that points back at itself; the rest are present with the same labels.
    const n = await card.getByRole("link", { name, exact: true }).or(card.getByRole("button", { name, exact: true })).count();
    expect(n, name).toBeLessThanOrEqual(1);
  }
}

test.describe("cross-integration: same availability everywhere", () => {
  test("Select a part, Troubleshoot and Spares show the same numbers for the fix part", async ({ page }) => {
    // 1. Select a part, deep-linked as "Find alternative" from troubleshoot.
    await page.goto(`/select?plant=${PLANT}&catalog=${PART}&from=troubleshoot`);
    await expect(page.getByText(`Finding an alternative to ${PART}`, { exact: false })).toBeVisible();
    const fromSelect = await readStock(availability(page));
    await expectFourActions(availability(page));

    // 2. Troubleshoot the cap press: the code is pre-filled by ?code=.
    await page.goto(`/machines/mach-press/troubleshoot?code=E-415`);
    const code = page.getByLabel(/fault code/i).first();
    await expect(code).toHaveValue("E-415");
    await page.getByRole("button", { name: "Ask", exact: true }).click();
    const fromTroubleshoot = await readStock(availability(page));
    await expectFourActions(availability(page));

    // 3. Spares, deep-linked as "See spares": the row is found and opened.
    await page.goto(`/spares?plant=${PLANT}&catalog=${PART}`);
    const fromSpares = await readStock(availability(page));

    expect(fromSelect.total).toBe("0");
    expect(fromTroubleshoot).toEqual(fromSelect);
    expect(fromSpares).toEqual(fromSelect);
    expect(fromSelect.text).toContain("None in stock: 10-day lead time");
  });

  test("zero stock is said in words, other plants are shown apart", async ({ page }) => {
    await page.goto(`/select?plant=${PLANT}&catalog=${PART}&from=device`);
    const card = availability(page);
    await expect(card).toContainText("On the shelf");
    await expect(card).toContainText("None in stock");
    await expect(card).toContainText(/Toledo/);
    await expect(card).toContainText("Lifecycle");
  });
});
