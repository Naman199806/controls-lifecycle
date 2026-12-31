import { expect, test } from "@playwright/test";
import { api, plantAndLines } from "./people";

/**
 * Brief 385 on the real stack: a person with a sign-in and no company follows an invite on a phone. The sign-in page
 * meets them with who invited them, speaks the language they pick, keeps that choice on their account, and the same
 * link a second time says it no longer works. All people and names are samples.
 */
const AUTH = process.env.STACK_AUTH_URL ?? "http://127.0.0.1:9166";
const INVITEE: { email: string; name: string } = JSON.parse(process.env.STACK_NEWCOMERS ?? "{}").invitee;

test.use({ viewport: { width: 390, height: 844 }, locale: "en-US" });

test("invite, sign-in and the first floor page in Spanish; a used link says what to do", async ({ page }) => {
  expect(INVITEE, "run through tests/stack/stack.py: it seeds the invitee").toBeTruthy();
  const owner = await api("owner");
  const company = (await owner.get("/tenants/me")).body.items[0];
  const { lines } = await plantAndLines(owner);
  const made = await owner.post(`/tenants/${company.id}/invites`, { email: INVITEE.email, role: "member", job: "technician", line_id: lines[0].id });
  expect(made.status).toBe(201);
  const q = new URLSearchParams({ r: "maintenance", j: "technician", l: lines[0].id, ln: lines[0].name, by: "Sample Owner", co: company.name, cid: company.id });
  const link = `/invite/${made.body.token}?${q}`;

  // Signed out, the link leads to sign-in, in the browser's language until the person picks another.
  await page.goto(link);
  await expect(page).toHaveURL(/\/login\?next=/);
  await expect(page.locator("[data-invited]")).toHaveText(`Sample Owner invited you to ${company.name}.`);
  await page.locator('[data-language-switch] button[lang="es"]').click();
  await expect(page.locator("[data-invited]")).toHaveText(`Sample Owner le invitó a ${company.name}.`);
  await page.getByLabel("Correo del trabajo").fill(INVITEE.email);
  await page.getByRole("button", { name: "Enviarme un enlace para entrar" }).click();
  await expect(page.getByText(`Busque en ${INVITEE.email} el enlace para entrar`)).toBeVisible();
  const mail = await page.request.get(`${AUTH}/_test/magic-link?email=${encodeURIComponent(INVITEE.email)}`);
  await page.goto((await mail.json()).link);

  await expect(page.getByRole("heading", { level: 1 })).toHaveText(`Sample Owner le invitó a ${company.name}`);
  await expect(page.locator("[data-invite-role]")).toHaveText("Técnico");
  const kept = page.waitForRequest((r) => r.method() === "PUT" && r.url().endsWith("/me/floor-settings"));
  await page.getByRole("button", { name: "Aceptar y unirme" }).click();
  await expect(page).toHaveURL(/\/my-work/);
  await expect(page.getByRole("heading", { level: 1, name: "Mi trabajo" })).toBeVisible();
  expect((await kept).postDataJSON()).toEqual({ locale: "es" });

  await page.goto(link);
  await page.getByRole("button", { name: "Aceptar y unirme" }).click();
  await expect(page.locator("[data-invite-dead]")).toContainText("Este enlace de invitación no funciona");
  await expect(page.locator("[data-invite-dead]")).toContainText("Pida a Sample Owner");
});
