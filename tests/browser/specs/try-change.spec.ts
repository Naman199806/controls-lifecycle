/**
 * Brief 347: "What if this stopped less?" from the KPI page, the three plain choices, the answer with its range and
 * what it rests on, no number on thin data, three side by side, one kept as a project beside what was measured.
 * mock project (offline sample data). SHOTS=<folder> writes the pictures at 390, 768 and 1440.
 */
import { expect, test, type Locator, type Page } from "@playwright/test";

const SHOTS = process.env.SHOTS;
const WIDTHS = [390, 768, 1440];

const expectNoPageOverflow = async (page: Page) =>
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);

/** On a phone the picture is one screen: put what it is about at the top of it. */
async function shot(page: Page, name: string, about?: Locator) {
  if (!SHOTS) return;
  const size = page.viewportSize()!;
  await page.mouse.move(0, 0);
  if (size.width <= 700) await about?.evaluate((el) => window.scrollTo(0, el.getBoundingClientRect().top + window.scrollY - 120));
  await page.screenshot({ path: `${SHOTS}/${name}-${size.width}.png`, fullPage: size.width > 700 });
}

async function addTry(page: Page, choice: string) {
  const panel = page.getByRole("region", { name: "Try a change" });
  await panel.getByLabel(choice).check();
  await panel.getByRole("button", { name: "See the effect" }).click();
}

for (const width of WIDTHS) {
  test(`from the biggest loss to three tries and a kept project at ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
    await page.goto("/lines/line-a1/kpis");
    await page.locator("main [data-what-if]").filter({ visible: true }).click();
    await expect(page).toHaveURL(/\/lines\/line-a1\/simulate\?machine=/);
    const panel = page.getByRole("region", { name: "Try a change" });
    await expect(panel.getByText("nothing is sent to the line")).toBeVisible();
    await expect(panel.getByLabel("Machine")).not.toHaveValue("");

    await addTry(page, "Fewer stops of this kind");
    const answer = page.getByTestId("try-answer");
    await expect(answer).toHaveCount(1);
    await expect(answer.first()).toContainText("points");
    await expect(page.getByTestId("try-basis").first()).toContainText("Readings from");
    await expect(page.getByText("Assumed, not measured").first()).toBeVisible();
    await addTry(page, "A shorter stop");
    await addTry(page, "More buffer after it");
    await expect(answer).toHaveCount(3);
    await expect(panel.getByRole("button", { name: "See the effect" })).toBeDisabled();
    await expectNoPageOverflow(page);
    await shot(page, "try-three", page.locator("[data-try]").first());

    await page.getByRole("button", { name: "Keep as improvement project" }).first().click();
    await page.getByLabel("Owner").fill("Sam Sample");
    await page.getByRole("button", { name: "Create project" }).click();
    await page.getByRole("link", { name: "Saved. Open the project" }).click();
    await expect(page.getByTestId("estimate-value")).toContainText("OEE points");
    await expect(page.getByTestId("measured-value")).toContainText("Not measured yet");

    await page.getByRole("button", { name: "Mark done and check the result" }).click();
    await expect(page.getByTestId("measured-value")).toContainText("for the whole line");
    await expect(page.getByTestId("estimate-judged")).toBeVisible();
    await expectNoPageOverflow(page);
    await shot(page, "estimate-measured", page.getByTestId("estimate-value"));
  });
}

test("too little data: what is missing, and no number", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/lines/line-a1/simulate?machine=mach-filler&reason=MAT");
  await addTry(page, "Fewer stops of this kind");
  const short = page.getByTestId("try-short");
  await expect(short).toContainText("Not enough data for a number");
  await expect(short).toContainText("4 so far, 5 needed");
  await expect(page.getByTestId("try-answer")).toHaveCount(0);
  await short.scrollIntoViewIfNeeded();
  await shot(page, "try-too-little");
});

test("in Spanish", async ({ page }) => {
  await page.addInitScript(() => window.localStorage.setItem("rl.locale", "es"));
  await page.goto("/lines/line-a1/simulate?machine=mach-press");
  const panel = page.getByRole("region", { name: "Probar un cambio" });
  await panel.getByRole("button", { name: "Ver el efecto" }).click();
  await expect(page.getByTestId("try-answer")).toContainText("puntos");
  await shot(page, "try-spanish");
});
