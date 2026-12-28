import { expect, test, type Page } from "@playwright/test";

/** Brief 365, mock mode (SAMPLE data): approving a line's signals in groups, by keyboard and on a phone.
 *  SCREENSHOTS=1 also writes docs/pictures/365. */
const PAGE = "/settings/integrations/connections?id=conn-1";

async function open(page: Page) {
  await page.goto(PAGE);
  await page.getByRole("button", { name: /Map signals/ }).click();
  const screen = page.getByTestId("signal-approval");
  await expect(screen.getByTestId("signal-group").first()).toBeVisible();
  return screen;
}

test("what does not fit comes first, a held group names the machine, one approval covers a group and can be undone", async ({ page }) => {
  const screen = await open(page);
  await expect(screen.getByRole("group", { name: "Which machine is “Caper”?" })).toBeVisible();
  await expect(screen.getByText("Its value is 17, which this signal cannot show.")).toBeVisible();
  await expect(screen.getByRole("button", { name: /approve all/i })).toHaveCount(0);
  await expect(screen.getByRole("checkbox")).toHaveCount(0);                  // nothing is preselected

  const runs = screen.getByRole("group", { name: /^Run state .* 3 machines/ });
  await expect(runs).toContainText("1 = running, 0 = stopped");
  await expect(runs.getByText("Value now: 1")).toHaveCount(3);
  await expect(runs.getByRole("button", { name: /^Approve: / })).toBeDisabled();
  await expect(runs).toContainText("Filler 3 says it is running while its counter stands still.");
  await runs.getByRole("button", { name: "Take Filler 3 out" }).click();
  const two = screen.getByRole("group", { name: /^Run state .* 2 machines/ });
  await two.getByRole("button", { name: /^Approve: / }).focus();
  await page.keyboard.press("Enter");

  const approved = screen.getByRole("region", { name: "Approved in groups" });
  await expect(approved).toContainText("on 2 machines");
  await approved.getByText("Show the 2 tags").click();
  await approved.getByRole("button", { name: "Take Filler 1 out" }).click();
  await expect(approved).toContainText("on 1 machine");
  await approved.getByRole("button", { name: /^Undo: / }).click();
  await expect(approved).toHaveCount(0);
});

test("answering a spelling moves its tag into the groups, and turning on is its own step", async ({ page }) => {
  const screen = await open(page);
  await screen.getByRole("button", { name: "Yes, it is Capper" }).click();
  await expect(screen.getByRole("group", { name: /Which machine is/ })).toHaveCount(0);
  const faults = screen.getByRole("group", { name: /^Fault code/ });
  await faults.getByRole("button", { name: /^Approve: / }).click();
  await screen.getByRole("button", { name: "Turn on 1 connection" }).click();
  await expect(page.getByText("The connection is on")).toBeVisible();
});

for (const width of [390, 768, 1440]) {
  test(`fits a ${width} px screen`, async ({ page }) => {
    await page.setViewportSize({ width, height: width < 500 ? 844 : 900 });
    const screen = await open(page);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    const box = await screen.getByRole("button", { name: /^Approve: / }).first().boundingBox();
    expect(box!.height).toBeGreaterThanOrEqual(36);
    if (process.env.SCREENSHOTS !== "1") return;
    await screen.scrollIntoViewIfNeeded();
    await page.mouse.move(0, 0);
    await page.screenshot({ path: `../../docs/pictures/365/signals-${width}.jpg`, type: "jpeg", quality: 70 });
    await screen.getByRole("group", { name: /^Run state .*machines/ }).scrollIntoViewIfNeeded();
    await page.screenshot({ path: `../../docs/pictures/365/group-${width}.jpg`, type: "jpeg", quality: 70 });
  });
}
