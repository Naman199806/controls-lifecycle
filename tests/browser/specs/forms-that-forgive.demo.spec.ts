import { expect, test, type Page } from "@playwright/test";
import { draftSaved } from "./settle";

/** Brief 252: forms that forgive. Mock project (offline web build). Not run locally; CI runs it. */

async function as(page: Page) {
  await page.addInitScript(() => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem("cl.persona.v1", JSON.stringify({ persona: "engineer", home_line_id: "line-a1" }));
    window.sessionStorage.setItem("cl.test.seeded", "1");
  });
}

test.describe("new ticket form", () => {
  test("the title error shows after leaving the field, not while typing", async ({ page }) => {
    await as(page);
    await page.goto("/tickets/new");
    const title = page.getByLabel("Title");
    await title.focus();
    await title.pressSequentially("ab");
    await title.fill("");
    await expect(page.getByText("Title is required.")).toHaveCount(0);
    await title.blur();
    await expect(page.getByText("Title is required.")).toBeVisible();
  });

  test("a description draft is offered back after a reload", async ({ page }) => {
    await as(page);
    await page.goto("/tickets/new");
    await page.getByLabel("Description (optional)").fill("Belt slips after the first shift");
    await draftSaved(page); // the draft saves after a short pause
    await page.reload();
    await expect(page.getByText(/Restore your draft from \d\d:\d\d\?/)).toBeVisible();
    await page.getByRole("button", { name: "Restore" }).click();
    await expect(page.getByLabel("Description (optional)")).toHaveValue("Belt slips after the first shift");
  });
});
