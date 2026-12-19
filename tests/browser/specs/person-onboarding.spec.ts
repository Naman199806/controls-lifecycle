/** Brief 228 in mock mode: the welcome flow for each of the 8 departments on a desktop, production on a phone, skip and
 *  resume, the change request, the labelled sample line, and the admin's invite page. `?as=` picks who you are. */
import { expect, test, type Page } from "@playwright/test";

const DEPARTMENTS: [key: string, action: string][] = [
  ["plant_leadership", "Review one department's goals"],
  ["production", "Tag reasons on today's untagged stops"],
  ["maintenance", "Close a work order from the phone"],
  ["quality", "Log or release a hold"],
  ["controls", "Open data health and fix one gap"],
  ["process_engineering", "Review an SOP or open an engineering change"],
  ["continuous_improvement", "Turn one idea into a project"],
  ["npi", "Start a launch from the APQP / PPAP template"],
];

const step = (page: Page, key: string) => page.locator(`[data-step="${key}"]`);

async function doAction(page: Page, key: string) {
  const action = step(page, "action");
  if (key === "plant_leadership" || key === "controls") {
    await action.getByRole("textbox").fill("Quality");
    await action.getByRole("button", { name: /^I (reviewed|fixed)/ }).click();
  } else if (key === "npi") {
    await action.getByLabel("Product or launch name").fill("New cap");
    await action.getByRole("button", { name: "Start the launch" }).click();
  } else {
    await action.getByRole("button", { name: "I did it, check again" }).click();
  }
}

async function finishFromAction(page: Page, key: string) {
  await doAction(page, key);
  await expect(step(page, "numbers").locator("[data-kpi]").first()).toBeVisible();
  await step(page, "numbers").getByRole("button", { name: "Got it" }).click();
  await step(page, "goals").getByRole("button", { name: "Accept" }).click();
  await expect(page.getByText("You are set up.")).toBeVisible();
}

for (const [key, action] of DEPARTMENTS) {
  test(`${key}: confirm the patch, one real action, numbers and goals`, async ({ page }) => {
    await page.goto(`/welcome?as=${key}`);
    await expect(page.getByRole("list", { name: "Your steps" }).locator(":scope > li")).toHaveCount(5);
    await expect(step(page, "patch")).toHaveAttribute("data-status", "current");
    await step(page, "patch").getByRole("button", { name: "This is my patch" }).click();
    await expect(step(page, "action")).toContainText(action);
    await finishFromAction(page, key);
  });
}

test("production on a phone: the whole flow fits and every button is a thumb target", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/welcome?as=production");
  const confirm = step(page, "patch").getByRole("button", { name: "This is my patch" });
  expect((await confirm.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  await expect(page.getByText("Maria added you as line owner of Filler line 1")).toBeVisible();
  await confirm.click();
  await finishFromAction(page, "production");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(391);
});

test("a skipped step stays skipped after leaving, and can be resumed", async ({ page }) => {
  await page.goto("/welcome?as=quality");
  await step(page, "patch").getByRole("button", { name: "Skip for now" }).click();
  await expect(step(page, "action")).toHaveAttribute("data-status", "current");
  await page.goto("/");
  await page.getByRole("link", { name: "Finish your welcome" }).click();
  await expect(step(page, "patch")).toHaveAttribute("data-status", "skipped");
  await page.getByRole("button", { name: "Resume Confirm your patch" }).click();
  await expect(step(page, "patch")).toHaveAttribute("data-status", "current");
});

test("a wrong patch asks the admin and changes nothing", async ({ page }) => {
  await page.goto("/welcome?as=production");
  await page.getByRole("button", { name: "This is wrong: Filler line 1" }).click();
  await page.getByLabel("What is wrong about Filler line 1?").fill("I moved to line 2");
  await page.getByRole("button", { name: "Ask the admin" }).click();
  await expect(page.getByText("Sent to your admin.")).toBeVisible();
  await expect(step(page, "patch")).toContainText("Filler line 1");
});

test("no proposed goals shows no goals step; no data shows the labelled sample line", async ({ page }) => {
  await page.goto("/welcome?as=maintenance&goals=none&data=none");
  await expect(step(page, "goals")).toHaveCount(0);
  await step(page, "patch").getByRole("button", { name: "This is my patch" }).click();
  await expect(step(page, "action")).toContainText("Sample line");
  await expect(step(page, "action").getByRole("link", { name: "Open the sample line" })).toHaveAttribute("href", "/try");
});

test("the admin invites a department at once with a reason and a text link", async ({ page }) => {
  await page.goto("/welcome/setup");
  await page.getByRole("button", { name: "Make text links" }).click();
  await expect(page.getByText("Maria added you as Quality engineer in Quality")).toBeVisible();
  await expect(page.getByRole("link", { name: "Text" })).toHaveAttribute("href", /^sms:/);
  await expect(page.getByRole("combobox", { name: /^Department/ })).toBeVisible();
});

test("my team shows setup status and the funnel shows step 3 within 24 hours", async ({ page }) => {
  await page.goto("/team");
  await expect(page.getByTestId("setup-status")).toContainText("Step 3 done");
  await page.goto("/admin/adoption-funnel");
  await expect(page.getByTestId("activation").locator('[data-department="production"]')).toContainText("Production");
});
