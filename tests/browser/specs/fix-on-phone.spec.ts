import { expect, test, type Page } from "@playwright/test";

/** Brief 177: fault to fixed on a phone (390 px), mock mode. QR landing -> alarm -> likely cause with its source and
 *  the spare's bin -> log the fix -> saved, in four taps after the page loads. The draft survives a reload. */
test.use({ viewport: { width: 390, height: 844 } });

async function landFromLabel(page: Page): Promise<void> {
  await page.goto("/floor/labels?line=line-a1");
  await page.getByRole("button", { name: "Print all labels" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Issued 3 label codes" })).toBeVisible();
  const row = page.getByRole("list", { name: "Machine labels" }).getByRole("listitem").filter({ hasText: "Filler PLC cell" });
  const code = (await row.getByTestId("label-code").textContent())?.trim() ?? "";
  await page.goto(`/floor/t/${code}`);
  await expect(page.getByTestId("machine-card").getByRole("heading", { name: "Filler PLC cell", exact: true })).toBeVisible();
}

const noSideScroll = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth);

test("QR landing to a logged fix in four taps", async ({ page }) => {
  await landFromLabel(page);
  expect(await noSideScroll(page)).toBe(true);
  // Open stops first, then "What's wrong?" above everything else.
  const wrong = page.getByTestId("whats-wrong");
  const box = await wrong.boundingBox();
  const startBox = await page.getByRole("button", { name: "Start work" }).boundingBox();
  expect(box!.y).toBeLessThan(startBox!.y);

  await page.getByRole("button", { name: /F-217: Filler stops on low air pressure/ }).click();                 // tap 1
  const fault = page.getByTestId("fault-view");
  const first = fault.getByRole("region", { name: "Cause 1" });
  await expect(first).toContainText("Replaced the cracked air line");
  await expect(first).toContainText("Line main, revision B");           // cited source
  await expect(first).toContainText(/Past incident/);
  await expect(fault).toContainText(/not .*compatible|decides whether a part is right and safe/);
  expect(await noSideScroll(page)).toBe(true);
  for (const b of await fault.getByRole("button").all()) expect((await b.boundingBox())!.height).toBeGreaterThanOrEqual(47.5);

  await first.getByRole("button", { name: "Log this fix" }).click();                                          // tap 2
  await expect(page.getByTestId("fix-for")).toContainText("F-217");
  await page.getByRole("button", { name: /Check the main regulator reads 6 bar/ }).click();                   // tap 3
  expect(await noSideScroll(page)).toBe(true);
  await page.getByRole("button", { name: "Save log" }).click();                                               // tap 4
  const logged = page.getByRole("list", { name: "Logged here" });
  await expect(logged).toContainText("Fault F-217: Check the main regulator reads 6 bar");
  await expect(page.getByTestId("sync-bar")).toContainText("All sent");
});

test("the fix draft survives a reload and is cleared once saved", async ({ page }) => {
  await landFromLabel(page);
  await page.getByRole("button", { name: /F-217: Filler stops/ }).click();
  await page.getByRole("region", { name: "Cause 1" }).getByRole("button", { name: "Log this fix" }).click();
  await page.getByLabel("What did you do?").fill("Half done, waiting on the air line");
  await page.getByRole("button", { name: /Reset F-217 on the HMI/ }).click();
  await page.reload();
  await expect(page.getByLabel("What did you do?")).toHaveValue("Half done, waiting on the air line");
  await expect(page.getByRole("button", { name: /Reset F-217 on the HMI/ })).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "Save log" }).click();
  await expect(page.getByRole("list", { name: "Logged here" })).toContainText("Half done, waiting on the air line");
  await page.getByRole("button", { name: /^Log work/ }).first().click();
  await expect(page.getByLabel("What did you do?")).toHaveValue("");
});
