import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 257: forms fill themselves. Mock project (offline web build, synthetic tickets).
 * The second ticket on the same machine needs only a title; each prefilled field says where it came from and clears in one click;
 * advanced fields fold under More; a filled form is saved as a template and picked from the form header.
 */
async function as(page: Page) {
  await page.addInitScript(() => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem("cl.persona.v1", JSON.stringify({ persona: "engineer", home_line_id: "line-a1" }));
    window.sessionStorage.setItem("cl.test.seeded", "1");
  });
}
const h1 = (page: Page) => page.getByRole("heading", { level: 1 }).filter({ visible: true });

test.describe("smart defaults on the new ticket form", () => {
  test("the second ticket on the same machine needs only a title, and each default says where it is from", async ({ page }) => {
    await as(page);
    await page.goto("/tickets/new");
    await expect(page.getByTestId("from-machine")).toHaveCount(0);                 // nothing to go on yet
    await expect(page.getByLabel("Labels (optional)")).toBeHidden();               // advanced fields are folded
    const machine = page.getByLabel("Machine");
    await machine.selectOption({ index: 1 });
    const machineId = await machine.inputValue();
    await page.getByLabel("Title").fill("Guard door sensor flickers");
    await page.getByLabel("Kind").selectOption({ label: "Controls check" });
    await page.getByLabel("Priority").selectOption({ label: "High" });
    await page.getByRole("button", { name: /^More/ }).click();
    await page.getByLabel("Assignee (doing the work, optional)").selectOption({ index: 1 });
    const assignee = await page.getByLabel("Assignee (doing the work, optional)").inputValue();
    await page.getByRole("button", { name: "Create ticket" }).click();
    await expect(h1(page)).toContainText("#10");

    await page.goto("/tickets/new");
    await expect(page.getByLabel("Machine")).toHaveValue(machineId);
    await expect(page.getByTestId("from-machine")).toContainText("from: your last ticket");
    await expect(page.getByLabel("Kind")).toHaveValue("controls_check");
    await expect(page.getByTestId("from-kind")).toContainText("from: your last on this machine");
    await expect(page.getByLabel("Priority")).toHaveValue("high");
    await expect(page.getByLabel("Assignee (doing the work, optional)")).toHaveValue(assignee);   // has a value: More opens by itself
    await page.getByLabel("Title").fill("Guard door sensor flickers again");
    await page.getByRole("button", { name: "Create ticket" }).click();
    await expect(h1(page)).toContainText("#10");
    await expect(page.getByText("Controls check").first()).toBeVisible();
  });

  test("one click clears a default and it stays cleared", async ({ page }) => {
    await as(page);
    await page.goto("/tickets/new");
    await page.getByLabel("Machine").selectOption({ index: 1 });
    await page.getByLabel("Title").fill("First");
    await page.getByLabel("Priority").selectOption({ label: "Low" });
    await page.getByRole("button", { name: "Create ticket" }).click();
    await expect(h1(page)).toContainText("#10");

    await page.goto("/tickets/new");
    await expect(page.getByLabel("Priority")).toHaveValue("low");
    await page.getByTestId("from-priority").getByRole("button", { name: "Clear" }).click();
    await expect(page.getByLabel("Priority")).toHaveValue("normal");
    await expect(page.getByTestId("from-priority")).toHaveCount(0);
    await page.getByTestId("from-machine").getByRole("button", { name: "Clear" }).click();
    await expect(page.getByLabel("Machine")).toHaveValue("");
  });

  test("a filled form is saved as a template and picked from the form header", async ({ page }) => {
    await as(page);
    await page.goto("/tickets/new");
    await expect(page.getByLabel("Template")).toHaveCount(0);
    await page.getByLabel("Title").fill("Weekly lube PM");
    await page.getByLabel("Priority").selectOption({ label: "Low" });
    await page.getByRole("button", { name: "Save as template" }).click();
    await page.getByLabel("Template name").fill("Weekly lube PM");
    await page.getByLabel("Share with the team").check();
    await page.getByRole("button", { name: "Save template" }).click();

    await page.goto("/tickets/new");
    await page.getByLabel("Title").fill("something else");
    await page.getByLabel("Template").selectOption({ label: "Weekly lube PM" });
    await expect(page.getByLabel("Title")).toHaveValue("Weekly lube PM");
    await expect(page.getByLabel("Priority")).toHaveValue("low");
    await page.getByRole("button", { name: "Delete template" }).click();
    await expect(page.getByLabel("Template")).toHaveCount(0);
  });
});

test.describe("smart defaults on the goal form", () => {
  test("measure and unit start from my last goal, and clear in one click", async ({ page }) => {
    await as(page);
    await page.goto("/goals");
    await page.getByRole("button", { name: "New goal" }).click();
    const form = page.getByRole("form", { name: "New goal" });
    await form.getByLabel("Goal").fill("Cut scrap");
    await form.getByLabel("Measure (KPI key)").fill("scrap_rate");
    await form.getByLabel("Unit").fill("%");
    await form.getByLabel("Starting value").fill("4");
    await form.getByLabel("Target").fill("2");
    await form.getByRole("button", { name: "Save goal" }).click();
    await expect(form).toBeHidden();

    await page.getByRole("button", { name: "New goal" }).click();
    const again = page.getByRole("form", { name: "New goal" });
    await expect(again.getByLabel("Measure (KPI key)")).toHaveValue("scrap_rate");
    await expect(page.getByTestId("from-kpi")).toContainText("from: your last goal");
    await page.getByTestId("from-kpi").getByRole("button", { name: "Clear" }).click();
    await expect(again.getByLabel("Measure (KPI key)")).toHaveValue("");
  });
});
