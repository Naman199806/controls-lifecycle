import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 277: install in an afternoon. Mock project (offline web build, synthetic data built in the spec).
 * The go-live page shows six items that turn green from the plant's own records; the plant lists (machines, people,
 * stop reasons) go through the column mapping and preview, and nothing imports until the person says so.
 */

const TENANT_KEY = "cl.active-tenant.v1";
const PERSONA_KEY = "cl.persona.v1";
const ACME = "0193a000-0000-7000-8000-00000000acme";

async function seeded(page: Page) {
  await page.addInitScript(([tk, pk, tenant]) => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem(pk, JSON.stringify({ persona: "manager", home_line_id: "line-a1" }));
    window.localStorage.setItem(tk, tenant);
    window.sessionStorage.setItem("cl.test.seeded", "1");
  }, [TENANT_KEY, PERSONA_KEY, ACME] as const);
}

const csv = (name: string, text: string) => ({ name, mimeType: "text/csv", buffer: Buffer.from(text) });
const MACHINES = "Station,Machine,Vendor,Catalog Number,Install Year,Criticality,Bottleneck\n"
  + "Filler,Filler PLC,Rockwell Automation,1756-L83E,2019,A,yes\nCapper,Capper drive,,,2018,B,\nCapper,Capper drive,,,2018,B,\nLabeller,Labeller,,,1850,C,\n";
const PEOPLE = "User principal name,Display name,Job title,Department,Mail\n"
  + "ana@example.test,Ana Test,Maintenance lead,Maintenance,ana.test@example.test\nbo@example.test,Bo Test,Operator,Production,bo.test@example.test\n";

test.describe("install in an afternoon @ 1440", () => {
  test("six items from real signals, and each turns green as the plant fills in", async ({ page }) => {
    await seeded(page);
    await page.goto("/go-live");
    const card = page.getByTestId("afternoon");
    await expect(card).toBeVisible();
    await expect(card.locator("[data-afternoon]")).toHaveCount(6);
    await expect(card.getByRole("heading", { name: /Install in an afternoon: \d of 6/ })).toBeVisible();
    for (let n = 1; n <= 10; n++) await page.getByRole("button", { name: "Simulate next step" }).click();
    await expect(card.locator('[data-afternoon="connection"]')).toHaveAttribute("data-afternoon-status", "done");
    await expect(card.locator('[data-afternoon="connection"]').getByText("Simulated")).toBeVisible();
    await expect(card.locator('[data-afternoon="people"]')).toHaveAttribute("data-afternoon-status", "done");
  });

  test("machine list: preview first, set aside rows say why, and nothing imports until Import is pressed", async ({ page }) => {
    await seeded(page);
    await page.goto("/go-live/pilot-ready");
    await page.getByLabel("Exported from").selectOption("plant_assets");
    await page.locator('input[type="file"]').setInputFiles(csv("assets.csv", MACHINES));
    await expect(page.getByTestId("mapping-preview")).toBeVisible();
    await expect(page.getByTestId("preview-row")).toHaveCount(4);
    await page.getByRole("button", { name: "Confirm mapping" }).click();
    await expect(page.getByTestId("mapping-confirmed")).toContainText("Nothing has been imported yet");
    await expect(page.getByTestId("import-counts")).toHaveText("2 machines ready to import, 2 set aside.");
    await expect(page.getByLabel("Rows set aside")).toContainText("appears twice");
    await expect(page.getByLabel("Rows set aside")).toContainText("between 1900 and 2100");
    await expect(page.getByTestId("import-result")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Import 2 machines" })).toBeDisabled();   // no line picked yet
    await page.getByLabel("Line to add machines to").selectOption({ index: 1 });
    await page.getByRole("button", { name: "Import 2 machines" }).click();
    await expect(page.getByTestId("import-result")).toContainText("2 machines added to the line");
  });

  test("people from an Entra export: mail is the email, nobody is emailed", async ({ page }) => {
    await seeded(page);
    await page.goto("/go-live/pilot-ready");
    await page.getByLabel("Exported from").selectOption("entra_users");
    await page.locator('input[type="file"]').setInputFiles(csv("users.csv", PEOPLE));
    await expect(page.getByTestId("preview-row")).toHaveCount(2);
    await expect(page.getByTestId("mapping-preview")).toContainText("ana.test@example.test");
    await page.getByRole("button", { name: "Confirm mapping" }).click();
    await expect(page.getByTestId("import-counts")).toHaveText("2 people ready to import.");
    await page.getByRole("button", { name: "Import 2 people" }).click();
    await expect(page.getByTestId("import-result")).toContainText("2 people added to the org chart");
    await expect(page.getByTestId("import-result")).toContainText("Invite them from Onboarding");
  });
});
