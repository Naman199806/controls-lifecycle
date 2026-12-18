import { expect, test, type Page } from "@playwright/test";
import { paint } from "./settle";

/**
 * Demo use cases (brief 133) in mock mode: /use-cases lists five stories, each card opens a guided walkthrough whose
 * steps deep-link into the real demo screens, and every number shows its source (a public benchmark link or
 * "demo scenario on sample data"). USE_CASES_SCREENSHOTS=1 also saves 1440 and 390 screenshots to docs/screenshots/133/
 * (USE_CASES_SCREENSHOT_DIR to choose another folder). Brief 150: the numbers are the one demo story's
 * (docs/demo-story.md, Lakeside Bottling, Line 2).
 */
const SHOT_DIR = process.env.USE_CASES_SCREENSHOT_DIR ?? "../../docs/screenshots/133";
const SHOTS = process.env.USE_CASES_SCREENSHOTS === "1";
const shot = async (page: Page, name: string) => {
  if (!SHOTS) return;
  const vp = page.viewportSize() ?? { width: 1440, height: 900 };
  for (const [w, h, tag] of [[1440, 900, "desktop-1440"], [390, 844, "mobile-390"]] as const) {
    await page.setViewportSize({ width: w, height: h });
    await paint(page);
    await page.screenshot({ path: `${SHOT_DIR}/${name}-${tag}.png`, fullPage: true });
  }
  await page.setViewportSize(vp);
};

const STORIES = [
  "Night-shift filler stop, owner away",
  "Discontinued Ethernet bridge",
  "The PLC change nobody approved",
  "Retrofit that proves itself",
  "New tech, senior expert retired",
];

test.describe("demo use cases", () => {
  test("five stories, each with sourced numbers and a walkthrough into the real screens", async ({ page }) => {
    await page.goto("/use-cases");
    await expect(page.getByRole("heading", { name: "Use cases", level: 1 })).toBeVisible();
    const list = page.getByRole("list", { name: "Use cases" });
    for (const s of STORIES) await expect(list).toContainText(s);
    await expect(page.getByRole("note")).toContainText("demo scenario on sample data");
    await expect(page.getByRole("link", { name: /Siemens, The True Cost of Downtime 2024 \(2024\)/ }).first())
      .toHaveAttribute("href", /siemens/);
    await shot(page, "use-cases");

    await page.getByRole("link", { name: `Open walkthrough: ${STORIES[0]}` }).click();
    await expect(page.getByRole("heading", { name: STORIES[0], level: 1 })).toBeVisible();
    await expect(page.getByText(/^Jan 12, 2027, Lakeside Bottling, Line 2\./).filter({ visible: true })).toBeVisible();
    await expect(page.getByText("$20,700", { exact: true }).filter({ visible: true })).toBeVisible();
    await expect(page.getByText("57.5 min", { exact: true }).filter({ visible: true })).toBeVisible();
    const steps = page.getByRole("list", { name: "Walkthrough steps" }).filter({ visible: true });
    await expect(steps.getByRole("link", { name: "Open Line cockpit" })).toHaveAttribute("href", "/lines/line-a1");
    await expect(steps.getByRole("link", { name: "Open Troubleshoot" })).toHaveAttribute("href", "/machines/mach-filler/troubleshoot");
    await shot(page, "night-shift");

    await page.goto("/use-cases/discontinued-ethernet-bridge");
    await expect(page.getByText("December 31, 2021", { exact: true }).filter({ visible: true })).toBeVisible();
    await expect(page.getByRole("link", { name: "Source: Rockwell Automation, 2021" }).filter({ visible: true }).first())
      .toHaveAttribute("href", "https://www.rockwellautomation.com/en-us/products/details.1756-enbt.html");

    await page.goto("/use-cases/retrofit-proves-itself");
    await expect(page.getByText("3 stops, 230 min", { exact: true }).filter({ visible: true })).toBeVisible();
    await expect(page.getByText("$82,800", { exact: true }).filter({ visible: true })).toBeVisible();
    await shot(page, "retrofit");

    // A walkthrough step opens the real screen.
    await page.getByRole("link", { name: "Open Retrofit" }).filter({ visible: true }).click();
    await expect(page).toHaveURL(/\/machines\/mach-press\/retrofit$/);
  });
});
