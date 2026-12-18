import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 256: capture in two taps. Mock project (offline web build, sample data). One + opens a sheet; one tap picks the kind,
 * the second saves. The line, shift and time are filled in; the toast says where it went with Undo and Add detail; with no
 * signal it waits on the device, says so, and sends when the connection is back.
 */

const LINE = "line-a1";
const toast = (page: Page) => page.getByTestId("capture-toast");
const sheet = (page: Page) => page.getByRole("dialog", { name: "Capture" });

/** The new item is in the shared ticket list (the same record the line pages read). */
async function showsInTickets(page: Page, text: string) {
  await page.goto("/tickets");
  await page.getByPlaceholder(/A number like/).fill(text);
  await expect(page.getByRole("link", { name: new RegExp(text) }).first()).toBeVisible();
}

async function stopInTwoTaps(page: Page, open: () => Promise<void>) {
  await open();                                                               // tap 0: the + (not counted: it is always there)
  await sheet(page).getByRole("button", { name: /^Stop/ }).click();            // tap 1: the kind
  await expect(page.getByTestId("capture-prefill")).toContainText(/shift/);
  await page.getByRole("button", { name: "Save stop" }).click();               // tap 2: save
  await expect(toast(page)).toContainText(/Stop logged on /);
}

test.describe("capture in two taps @ 390", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("a stop is logged in two taps and shows on the line", async ({ page }) => {
    await page.goto(`/lines/${LINE}/work`);
    await stopInTwoTaps(page, () => page.getByRole("button", { name: "Capture", exact: true }).click());
    await expect(toast(page).getByRole("button", { name: "Undo" })).toBeVisible();
    await expect(toast(page).getByRole("link", { name: "Add detail" })).toHaveAttribute("href", /^\/tickets\//);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(391);
    await showsInTickets(page, "Stop ·");
  });

  test("the sheet is prefilled with this line and remembers the last one on this device", async ({ page }) => {
    await page.goto(`/lines/${LINE}`);
    await page.getByRole("button", { name: "Capture", exact: true }).click();
    await sheet(page).getByRole("button", { name: /^Idea/ }).click();
    const line = page.getByRole("combobox", { name: "Line" });
    const first = await line.inputValue();
    expect(first).toBe(LINE);
    const other = await line.locator("option").evaluateAll((o) => (o as HTMLOptionElement[]).map((x) => x.value).find((v) => v !== "line-a1") ?? "");
    test.skip(!other, "the sample plant has one line");
    await line.selectOption(other);
    await page.getByRole("button", { name: "Save idea" }).click();
    await expect(toast(page)).toContainText(/Idea logged/);
    await page.goto("/reports");
    await page.getByRole("button", { name: "Capture", exact: true }).click();
    await sheet(page).getByRole("button", { name: /^Note/ }).click();
    await expect(page.getByRole("combobox", { name: "Line" })).toHaveValue(other);
  });

  test("undo takes it back; add detail opens the item", async ({ page }) => {
    await page.goto(`/lines/${LINE}`);
    await stopInTwoTaps(page, () => page.getByRole("button", { name: "Capture", exact: true }).click());
    await toast(page).getByRole("button", { name: "Undo" }).click();
    await expect(toast(page)).toHaveCount(0);
    await page.getByRole("button", { name: "Capture", exact: true }).click();
    await sheet(page).getByRole("button", { name: /^Fault/ }).click();
    await page.getByLabel("What happened").fill("F0033 on the capper");
    await page.getByRole("button", { name: "Save fault" }).click();
    await toast(page).getByRole("link", { name: "Add detail" }).click();
    await expect(page).toHaveURL(/\/tickets\/[^/]+$/);
    await expect(page.getByText("F0033 on the capper").first()).toBeVisible();
  });

  test("a photo capture needs its photo", async ({ page }) => {
    await page.goto(`/lines/${LINE}`);
    await page.getByRole("button", { name: "Capture", exact: true }).click();
    await sheet(page).getByRole("button", { name: /^Photo/ }).click();
    await page.getByRole("button", { name: "Save photo" }).click();
    await expect(page.getByRole("alert")).toContainText(/photo/i);
    const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==", "base64");
    await page.getByLabel("Add photo").setInputFiles({ name: "jam.png", mimeType: "image/png", buffer: png });
    await expect(page.getByText("jam.png")).toBeVisible();
    await page.getByRole("button", { name: "Save photo" }).click();
    await expect(toast(page)).toContainText(/Photo logged/);
  });

  test("with no signal it waits, says so, and sends when back online", async ({ page, context }) => {
    await page.goto(`/lines/${LINE}`);
    await page.evaluate(() => window.localStorage.removeItem("cl.capture.queue.v1"));
    // The sheet loads after first paint (bundle budget); let it arrive before the signal drops.
    await page.waitForFunction(() => document.querySelector("[data-capture-host]") !== null);
    await context.setOffline(true);
    await page.getByRole("button", { name: "Capture", exact: true }).click();
    await sheet(page).getByRole("button", { name: /^Stop/ }).click();
    await expect(sheet(page)).toContainText(/No signal/);
    await page.getByRole("button", { name: "Save stop" }).click();
    await expect(toast(page)).toContainText(/Sending when online/);
    await expect(page.getByTestId("capture-badge")).toHaveText("Sending when online · 1");
    await context.setOffline(false);
    await expect(page.getByTestId("capture-badge")).toHaveCount(0, { timeout: 20_000 });
  });
});

test.describe("capture in two taps @ 1440", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("the + is in the top bar, opens the sheet, and a stop is two taps", async ({ page }) => {
    await page.goto(`/lines/${LINE}/work`);
    await expect(page.locator("[data-capture-fab]")).toBeHidden();
    await stopInTwoTaps(page, () => page.locator("[data-new-ticket]").filter({ visible: true }).click());
    await showsInTickets(page, "Stop ·");
  });

  test("C opens the sheet and Escape closes it", async ({ page }) => {
    await page.goto(`/lines/${LINE}`);
    await page.getByRole("main").click({ position: { x: 5, y: 5 } });
    await page.keyboard.press("c");
    await expect(sheet(page)).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(sheet(page)).toHaveCount(0);
  });
});
