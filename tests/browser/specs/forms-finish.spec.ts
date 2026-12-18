import { expect, test, type Locator, type Page } from "@playwright/test";
import { draftSaved } from "./settle";
import { resolve } from "node:path";

/**
 * Brief 254: forms that forgive, finished. Mock project (offline web build, synthetic sample).
 * A settings page guards unsaved edits in the dialog kit (no window.confirm), import mapping keeps a draft and offers it back
 * with its time, and closing a ticket gives a 10-second Undo that puts it back.
 */

const FIXTURES = resolve(__dirname, "..", "..", "fixtures", "pilot_ready");
const vis = (l: Locator) => l.filter({ visible: true });

async function as(page: Page) {
  await page.addInitScript(() => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem("cl.persona.v1", JSON.stringify({ persona: "engineer", home_line_id: "line-a1" }));
    window.sessionStorage.setItem("cl.test.seeded", "1");
  });
}

test.describe("settings page: unsaved guard and Saved in words", () => {
  test("leaving a line-settings page with edits asks in a dialog; saving says Saved and clears the guard", async ({ page }) => {
    await as(page);
    let native = 0;
    page.on("dialog", (d) => { native++; void d.dismiss(); });          // a native confirm would land here: there must be none
    await page.goto("/alerts/settings?line=line-a1");
    const field = page.getByLabel("Group repeats within");
    await field.fill("0");
    await field.blur();
    await expect(page.getByText("Group repeats within 1 to 1440 minutes.")).toBeVisible();   // inline error after blur

    await page.getByRole("button", { name: "Save line settings" }).click();
    const summary = page.getByRole("alert").filter({ hasText: "Fix this before saving" });
    await expect(summary).toBeVisible();                                                    // error summary, nothing saved
    await expect(summary).toBeFocused();

    await field.fill("30");
    await page.getByRole("link", { name: "Alert health" }).click();
    const leave = page.getByRole("alertdialog", { name: "Leave without saving?" });
    await expect(leave).toBeVisible();
    await leave.getByRole("button", { name: "Keep editing" }).click();
    await expect(page).toHaveURL(/\/alerts\/settings/);
    expect(native).toBe(0);

    await page.getByRole("button", { name: "Save line settings" }).click();
    await expect(page.getByTestId("saved-notice")).toHaveText("Line settings saved.");
    await page.getByRole("link", { name: "Alert health" }).click();
    await expect(page).toHaveURL(/\/alerts\/health/);                                       // nothing unsaved: no question
  });
});

test.describe("import mapping", () => {
  test("a draft mapping is offered back with its time after a reload, and nothing imports until confirmed", async ({ page }) => {
    await as(page);
    page.on("dialog", (d) => void d.accept());                                              // the reload's leave-page prompt
    await page.goto("/go-live/pilot-ready");
    const card = page.getByTestId("import-mapping");
    const open = async () => {
      await card.getByLabel("Exported from").selectOption({ label: "MES downtime report (CSV)" });
      await card.getByLabel("Exported CSV file").setInputFiles(resolve(FIXTURES, "mes_downtime.csv"));
      await expect(page.getByTestId("mapping-columns")).toBeVisible();
    };
    await open();
    await expect(page.getByTestId("preview-row")).toHaveCount(4);                           // the fixture has 4 rows (the cap of 10 is unit tested)
    await expect(page.getByTestId("mapping-preview")).toContainText("Filler 1");

    // Two columns on one field: the error names the column, after blur.
    const shift = page.getByLabel("Field for column Shift");
    await shift.focus();                                                                    // selecting alone does not focus the box
    await shift.selectOption({ label: "Machine" });
    await shift.blur();
    await expect(page.getByText(/Machine is also fed by/).first()).toBeVisible();
    await page.getByRole("button", { name: "Confirm mapping" }).click();
    await expect(page.getByRole("alert").filter({ hasText: "before saving" })).toBeVisible();
    await expect(page.getByTestId("mapping-confirmed")).toHaveCount(0);                     // blocked: nothing confirmed

    // A valid change that is only a draft: Shift is kept as a note.
    await shift.selectOption({ label: "Note" });
    await draftSaved(page);                                                         // the draft is saved after a short pause
    await page.reload();
    await open();
    const offer = page.getByRole("status").filter({ hasText: /Restore your draft from \d\d:\d\d\?/ });
    await expect(offer).toBeVisible();
    await offer.getByRole("button", { name: "Restore" }).click();
    await expect(page.getByLabel("Field for column Shift")).toHaveValue("notes");

    await expect(page.getByTestId("mapping-confirmed")).toHaveCount(0);
    await page.getByRole("button", { name: "Confirm mapping" }).click();
    await expect(page.getByTestId("mapping-confirmed")).toContainText("Nothing has been imported yet");
  });
});

test.describe("undo", () => {
  test("closing a ticket acts at once; Undo within 10 seconds puts the status back", async ({ page }) => {
    await as(page);
    await page.goto("/tickets/seed-8");
    const status = vis(page.getByRole("combobox", { name: "Status", exact: true }));
    const before = await status.inputValue();
    await vis(page.getByRole("combobox", { name: "Close as" })).selectOption({ label: "Fixed" });
    await expect(status).toHaveValue("done");
    const toast = page.getByRole("status").filter({ hasText: /^Closed .*Undo/ });
    await expect(toast).toBeVisible();
    await toast.getByRole("button", { name: "Undo" }).click();
    await expect(status).toHaveValue(before);
    await expect(toast).toHaveCount(0);

    // Reopening is undoable too: close, reopen from the status box, Undo closes it again.
    await vis(page.getByRole("combobox", { name: "Close as" })).selectOption({ label: "Fixed" });
    await expect(status).toHaveValue("done");
    await status.selectOption({ label: "In progress" });
    const reopened = page.getByRole("status").filter({ hasText: /Reopened .*Undo/ });
    await expect(reopened).toBeVisible();
    await reopened.getByRole("button", { name: "Undo" }).click();
    await expect(status).toHaveValue("done");
  });
});
