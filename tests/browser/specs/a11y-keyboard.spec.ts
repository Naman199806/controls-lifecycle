import { expect, test, type Page } from "@playwright/test";
import { pressVia, skipToMain, tabTo, typeInto } from "../audit/keyboard";
import { settle } from "../audit/a11y";

/**
 * Brief 272: the top task of each department, done with the keyboard alone (the mouse is never used: no click, no
 * fill). Focus is visible on every Tab stop, no stop is a trap, and dialogs take focus in and give it back.
 * Departments and tasks follow brief 266 (docs/departments.md).
 */
const PERSONA_KEY = "cl.persona.v1";
const seed = (page: Page, persona: string) => page.addInitScript(([k, v]) => {
  if (window.sessionStorage.getItem("cl.kb.seeded")) return;
  window.localStorage.setItem(k, v);
  window.sessionStorage.setItem("cl.kb.seeded", "1");
}, [PERSONA_KEY, JSON.stringify({ persona, home_line_id: "line-a1", auto: true })] as const);

/** After a link, focus is on the new page: on <main>, or on a control the page itself chose (an autofocused field). Never lost on the body. */
async function focusInPage(page: Page) {
  await expect.poll(() => page.evaluate(() => { const a = document.activeElement; return !!a && a !== document.body && !!document.getElementById("main")?.contains(a); }), "after a link, focus is in the new page").toBe(true);
}

async function open(page: Page, path: string) {
  await page.goto(path);
  await settle(page);
}

test.describe("keyboard only: the top task of each department", () => {
  test("maintenance: alert, work order", async ({ page }) => {
    await seed(page, "maintenance");
    await open(page, "/me/alerts");
    await skipToMain(page);
    await pressVia(page, page.getByRole("main").getByRole("link", { name: "Open" }).first());
    await expect(page).toHaveURL(/\/machines\/mach-press\/troubleshoot\?code=E-415$/);
    await settle(page);
    await focusInPage(page);
    await expect(page.getByRole("main").getByRole("link", { name: "Create work order" })).toBeVisible();
    await pressVia(page, page.getByRole("main").getByRole("link", { name: "Create work order" }));
    await expect(page).toHaveURL(/\/tickets\/new\?kind=work_order/);
    await settle(page);
    await focusInPage(page);
    await pressVia(page, page.getByRole("main").getByRole("button", { name: "Create ticket" }));
    await expect(page.getByRole("heading", { level: 1 })).toContainText("Fault E-415 on Cap press");
  });

  test("controls: request an engineering change", async ({ page }) => {
    await seed(page, "controls");
    await open(page, "/lines/line-a1/changes");
    const main = page.getByRole("main");
    await skipToMain(page);
    await pressVia(page, main.getByRole("link", { name: "Request a change" }));
    await expect(page).toHaveURL(/\/changes\/new$/);
    await settle(page);
    await focusInPage(page);
    await typeInto(page, main.getByLabel("Title"), "Re-approve capper program");
    await typeInto(page, main.getByLabel("Why is it needed?"), "The filler program changed without a request on file");
    await typeInto(page, main.getByLabel("Risk notes"), "Cap torque setpoint moved");
    await typeInto(page, main.getByLabel("Rollback plan"), "Download v1 from the program history");
    await tabTo(page, main.getByRole("checkbox", { name: "Filler F-12" }));
    await page.keyboard.press("Space");
    await expect(main.getByRole("checkbox", { name: "Filler F-12" })).toBeChecked();
    await pressVia(page, main.getByRole("button", { name: "Send for approval" }));
    await expect(page.getByRole("heading", { level: 1, name: "Change request" })).toBeVisible();
  });

  test("quality: open the hold in the queue", async ({ page }) => {
    await seed(page, "quality");
    await open(page, "/");
    await skipToMain(page);
    await pressVia(page, page.getByRole("main").getByRole("link", { name: /^#1009 Label misprint on lot 2231/ }));
    await expect(page).toHaveURL(/\/tickets\/seed-9$/);
    await expect(page.getByRole("heading", { level: 1 })).toContainText("hold the pallets");
  });

  test("production: start an operator round", async ({ page }) => {
    await seed(page, "engineer");
    await open(page, "/floor/rounds");
    await skipToMain(page);
    await pressVia(page, page.getByRole("button", { name: "Start Filler line daily care" }));
    await expect(page.getByRole("textbox", { name: "Label code" })).toBeVisible();
  });

  test("plant leadership: scorecard to a line's story", async ({ page }) => {
    await seed(page, "manager");
    await open(page, "/");
    await skipToMain(page);
    await pressVia(page, page.getByRole("main").getByRole("link", { name: /^Filler line 1/ }));
    await expect(page).toHaveURL(/\/lines\/line-a1\/story$/);
  });
});

test.describe("keyboard only: dialogs", () => {
  for (const [label, trigger, dialog] of [
    ["help", (p: Page) => p.getByTestId("help-button"), (p: Page) => p.locator("[role=dialog]:not([inert])")],
    ["capture", (p: Page) => p.getByRole("button", { name: "Capture" }).first(), (p: Page) => p.locator("[role=dialog]:not([inert])")],
  ] as const) {
    test(`${label}: focus goes in, stays in, and returns to the button on Escape`, async ({ page }) => {
      await seed(page, "manager");
      await open(page, "/");
      const button = trigger(page);
      await tabTo(page, button);
      await page.keyboard.press("Enter");
      const box = dialog(page).first();
      await expect(box).toBeVisible();
      await expect.poll(() => box.evaluate((el) => el.contains(document.activeElement))).toBe(true);
      for (let i = 0; i < 25; i++) {
        await page.keyboard.press("Tab");
        // Base UI parks focus for an instant on its own guard element at the ends of the trap, then wraps it back inside.
        if (await page.evaluate(() => document.activeElement?.hasAttribute("data-base-ui-focus-guard") ?? false)) await expect.poll(() => box.evaluate((el) => el.contains(document.activeElement))).toBe(true);
        const where = await page.evaluate(() => { const a = document.activeElement; return `${a?.tagName} ${(a?.getAttribute("aria-label") ?? a?.textContent ?? "").trim().slice(0, 40)}`; });
        expect(await box.evaluate((el) => el.contains(document.activeElement)), `Tab ${i + 1} left the dialog, to ${where}`).toBe(true);
      }
      await page.keyboard.press("Escape");
      await expect(box).toBeHidden();
      await expect(button).toBeFocused();
    });
  }
});
