import { expect, test, type Page } from "@playwright/test";
import { paint } from "./settle";

/**
 * Line Hub (brief 121) in mock mode, playing the four sample people with "View as":
 * Erin drafts a guide in her workspace -> publishes it to Filler line 1 -> Ben (backup) approves it while Olga (owner)
 * is away -> Tom (maintenance) reads it on a phone (a copy is kept on the device for no-network nights) ->
 * Olga hands Erin's work over to Ben. Also: safety content waits for the owner or a safety reviewer.
 * LINE_HUB_SCREENSHOTS=1 also saves 1440 and 390 screenshots to docs/screenshots/121/.
 */
const SHOTS = process.env.LINE_HUB_SCREENSHOTS === "1";
const shot = async (page: Page, name: string) => {
  if (!SHOTS) return;
  const vp = page.viewportSize() ?? { width: 1440, height: 900 };
  for (const [w, h, tag] of [[1440, 900, "desktop-1440"], [390, 844, "mobile-390"]] as const) {
    await page.setViewportSize({ width: w, height: h });
    await paint(page);
    await page.screenshot({ path: `../../docs/screenshots/121/${name}-${tag}.png`, fullPage: true });
  }
  await page.setViewportSize(vp);
};
const LINE = "/lines/line-a1/hub";

async function viewAs(page: Page, who: string) {
  // Next keeps the previous route mounted (hidden) after a client navigation: pick the visible picker.
  await page.getByLabel("View as").filter({ visible: true }).selectOption({ label: who });
}

test.describe("line hub", () => {
  test("draft, publish, backup approves while the owner is away, floor reads it, handover", async ({ page }) => {
    await page.goto(LINE);
    await expect(page.getByRole("heading", { name: "Line main", level: 1 })).toBeVisible();
    await expect(page.getByRole("status").filter({ hasText: "Olga Novak is away" })).toContainText("Ben Okafor is covering reviews and questions.");
    await expect(page.getByRole("list", { name: "Line main items" })).toContainText("Filler stops on low air pressure");
    await shot(page, "line-main");

    // Erin drafts a guide in her own workspace
    await page.goto("/workspace");
    await viewAs(page, "Erin Walsh (Controls engineer)");
    await page.getByLabel("Title", { exact: true }).fill("Capper jam E21");
    await page.getByLabel("Text", { exact: true }).fill("1. Stop the capper at the end of the cycle.\n2. Clear the cap from the starwheel.\n3. Reset E21 on the HMI.");
    await page.getByRole("button", { name: "Save draft" }).click();
    const mine = page.getByRole("region", { name: "My drafts" });
    await expect(mine).toContainText("Capper jam E21");
    await mine.getByLabel("Select Capper jam E21").check();
    await page.getByLabel("Reason").fill("Night shift lost 40 min on E21");
    await shot(page, "workspace-publish");
    await page.getByRole("button", { name: "Send for review" }).click();
    await expect(page.getByRole("status").filter({ hasText: "Sent for review" })).toContainText("Waiting on Ben Okafor (covering while the owner is away)");

    // Ben, the backup, approves it from his review queue
    await viewAs(page, "Ben Okafor (Backup)");
    const queue = page.getByRole("region", { name: "Waiting for my review" });
    await expect(queue).toContainText("Capper jam E21");
    await queue.getByRole("link", { name: /Capper jam E21/ }).click();
    await expect(page.getByRole("heading", { name: "Change request", level: 1 })).toBeVisible();
    await expect(page.getByRole("list", { name: "Diff for Capper jam E21" })).toContainText("Clear the cap from the starwheel");
    await shot(page, "change-request");
    await page.getByRole("button", { name: "Approve and publish" }).click();
    await expect(page.getByRole("status").filter({ hasText: "Merged into line main" })).toContainText("Approved by Ben Okafor (covering for Olga Novak)");

    // Tom reads it on his phone at night, then again with no network
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(LINE);
    await viewAs(page, "Tom Reyes (Maintenance)");
    await page.getByRole("list", { name: "Line main items" }).getByRole("link", { name: /Capper jam E21/ }).click();
    await expect(page.getByRole("region", { name: "Capper jam E21" })).toContainText("Approved by Ben Okafor");
    await shot(page, "floor-read");
    // a copy is kept on the phone for when the network is down
    expect(await page.evaluate(() => localStorage.getItem("racklore.line-main.v1"))).toContain("Capper jam E21");
    await page.setViewportSize({ width: 1440, height: 900 });

    // Erin leaves: Olga hands her work over to Ben
    await page.goto("/workspace/handover");
    await expect(page.getByRole("heading", { name: "Hand over line work", level: 1 })).toBeVisible();
    await viewAs(page, "Olga Novak (Line owner)");
    await page.getByLabel("Who is leaving").selectOption({ label: "Erin Walsh (Controls engineer)" });
    await expect(page.getByRole("region", { name: "What they own" })).toContainText("Servo sizing for the 2027 retrofit");
    await expect(page.getByText("Handover needed before removal")).toBeVisible();
    await page.getByLabel("Move it to").selectOption({ label: "Ben Okafor (Backup)" });
    await shot(page, "handover");
    await page.getByRole("button", { name: "Hand over everything" }).click();
    await expect(page.getByRole("status").filter({ hasText: "Nothing was deleted" })).toContainText("Erin Walsh can now be removed.");
    await expect(page.getByText("Nothing blocks removal")).toBeVisible();
  });

  test("safety content waits for the owner or a safety reviewer; stewards warn without a backup", async ({ page }) => {
    await page.goto("/workspace");
    await viewAs(page, "Erin Walsh (Controls engineer)");
    await page.getByLabel("Kind").selectOption({ label: "SOP" });
    await page.getByLabel("Title", { exact: true }).fill("Starwheel change");
    await page.getByLabel("Text", { exact: true }).fill("Apply LOTO on the main disconnect, then open the guard door.");
    await expect(page.getByText(/Touches safety \(loto, guard\)/)).toBeVisible();
    await page.getByRole("button", { name: "Save draft" }).click();
    await page.getByRole("region", { name: "My drafts" }).getByLabel("Select Starwheel change").check();
    await page.getByLabel("Reason").fill("New starwheel");
    await page.getByRole("button", { name: "Send for review" }).click();
    await page.getByRole("status").filter({ hasText: "Sent for review" }).getByRole("link").click();
    await expect(page.getByRole("heading", { name: "Change request", level: 1 })).toBeVisible();
    await expect(page.getByRole("region", { name: "Routing" })).toContainText("nobody qualified is available");
    await viewAs(page, "Ben Okafor (Backup)");
    await expect(page.getByRole("button", { name: "Approve and publish" })).toHaveCount(0);

    await page.goto(`${LINE}/stewards`);
    await expect(page.getByRole("heading", { name: "Stewards and away", level: 1 })).toBeVisible();
    await viewAs(page, "Olga Novak (Line owner)");
    await page.getByRole("button", { name: "Remove Ben Okafor" }).click();
    await expect(page.getByRole("status").filter({ hasText: "No backup steward" })).toBeVisible();
    await page.getByRole("button", { name: "Save stewards" }).click();
    await expect(page.getByRole("status").filter({ hasText: "Saved." })).toBeVisible();
    await shot(page, "stewards");
  });
});
