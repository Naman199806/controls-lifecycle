import { expect, test } from "@playwright/test";

/** Brief 239: an empty page names what is missing and offers one next step, only to someone who may take it. */
const SAMPLE_KEY = "rl:my-lines-sample";
const VIEWER_KEY = "rl.access.viewer";

test("an admin with no lines gets one button to import the org", async ({ page }) => {
  await page.addInitScript((key) => window.localStorage.setItem(key, "0"), SAMPLE_KEY);
  await page.goto("/my-lines");
  const box = page.locator('[data-next-step="importOrg"]');
  await expect(box).toContainText("You own no lines yet");
  await expect(box.getByRole("link", { name: "Import your org" })).toHaveAttribute("href", "/settings/org");
});

test("someone who cannot edit the org is told who can, with no button for it", async ({ page }) => {
  await page.addInitScript(([sample, viewer]) => {
    window.localStorage.setItem(sample, "0");
    window.localStorage.setItem(viewer, JSON.stringify({ department: "maintenance", level: "individual" }));
  }, [SAMPLE_KEY, VIEWER_KEY] as const);
  await page.goto("/my-lines");
  const box = page.locator('[data-next-step="importOrg"]');
  await expect(box).toContainText("Ask Dana Ortiz (sample) to import the org chart.");
  await expect(box.getByRole("link", { name: "Import your org" })).toHaveCount(0);
});
