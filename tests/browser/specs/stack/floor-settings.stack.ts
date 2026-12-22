import { expect, test } from "@playwright/test";
import { api, as } from "./people";

/**
 * Brief 319: language, glove mode and glare mode follow the person. Spanish is set in one browser; the same person
 * signs in on another and sees Spanish. Signing out gives that browser its own settings back.
 * Uses the maintenance person and puts their settings back to English, so later specs read English.
 */
test.afterAll(async () => {
  await (await api("maintenance")).put("/me/floor-settings", { locale: "en", glove: true, glare: false });
});

test("set Spanish on one browser, sign in on another, see Spanish", async ({ browser }) => {
  const first = await as(browser, "maintenance");
  await first.page.goto("/floor");
  await first.page.getByRole("button", { name: "Cambiar a español" }).click();
  await expect(first.page.getByText("Escanear máquina").first()).toBeVisible();
  await first.page.getByTestId("contrast-toggle").click();
  const a = await api("maintenance");
  await expect.poll(async () => (await a.get("/me/floor-settings")).body).toMatchObject({ locale: "es", glare: true });
  await first.context.close();

  const second = await as(browser, "maintenance");   // a new browser profile: nothing cached but the sign-in
  const page = second.page;
  await page.goto("/floor/stops");
  await expect(page.getByRole("heading", { name: "Paros que necesitan un motivo" })).toBeVisible();
  await expect(page.locator("[data-floor-contrast]").first()).toHaveAttribute("data-floor-contrast", "on");
  await page.goto("/my-work");
  await expect(page.getByRole("navigation", { name: "Navegación principal" }).getByRole("link", { name: "Inicio", exact: true }).first()).toBeVisible();
  await second.context.close();
});
