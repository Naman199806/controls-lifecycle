import { expect, test, type Page } from "@playwright/test";

/** Brief 247: the org chart like Teams. Mock project (offline web build, labelled sample company, the viewer is an admin).
 *  Render, search, drag to move with a confirm and undo, a refused drop, Alt-drop for a dotted line, and the keyboard way. */

const box = (page: Page, id: string) => page.locator(`[data-chart-box][data-position="${id}"]`);

async function open(page: Page) {
  await page.goto("/settings/org");
  await expect(page.getByRole("heading", { name: "Org chart" })).toBeVisible();
  await expect(page.getByRole("tree", { name: "Org chart boxes" })).toBeVisible();
  await expect(box(page, "p-dana.ortiz")).toBeVisible();
}

test("the chart is the default view, with boxes, connectors and the department chip", async ({ page }) => {
  await open(page);
  await expect(page.getByRole("tab", { name: "Chart" })).toHaveAttribute("aria-selected", "true");
  await expect(box(page, "p-sup.filler")).toContainText("Taylor Moss");
  await expect(box(page, "p-sup.filler")).toContainText("Production");
  expect(await page.locator("[data-testid=org-chart] svg path").count()).toBeGreaterThan(10);
  await page.getByRole("tab", { name: "Tree" }).click();                          // the list-style views stay
  await expect(page.getByRole("tree", { name: "Reporting lines" })).toBeVisible();
});

test("search flies to a person and shows the chain up to the top", async ({ page }) => {
  await open(page);
  await page.getByRole("combobox", { name: "Find a person" }).fill("Taylor");
  await page.getByRole("option", { name: /Taylor Moss/ }).click();
  const chain = page.getByRole("navigation", { name: "Chain up to the top" });
  await expect(chain).toContainText("Dana Ortiz");
  await expect(chain).toContainText("Chris Boyd");
  await expect(chain.getByRole("button", { name: "Taylor Moss" })).toHaveAttribute("aria-current", "true");
  await expect(box(page, "p-sup.filler")).toBeFocused();
});

test("collapsing a branch hides its people and shows how many", async ({ page }) => {
  await open(page);
  await expect(box(page, "p-op.one")).toBeVisible();
  await page.getByRole("button", { name: /^Hide 5 under Chris Boyd/ }).click();
  await expect(box(page, "p-op.one")).toHaveCount(0);
  await page.getByRole("button", { name: /^Show 5 under Chris Boyd/ }).click();
  await expect(box(page, "p-op.one")).toBeVisible();
});

test("dragging a person onto another manager asks first, moves the branch, and can be undone", async ({ page }) => {
  await open(page);
  await box(page, "p-sup.filler").dragTo(box(page, "p-sup.pack"));
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("Taylor Moss and 2 reports move from Chris Boyd to Casey Lund.");
  await expect(dialog.getByRole("list", { name: "Who moves" })).toContainText("Alex Gray");
  await dialog.getByRole("button", { name: "Move", exact: true }).click();
  const status = page.getByRole("status").filter({ hasText: "Moved." });
  await expect(status).toBeVisible();
  await page.getByRole("combobox", { name: "Find a person" }).fill("Taylor");
  await page.getByRole("option", { name: /Taylor Moss/ }).click();
  await expect(page.getByRole("navigation", { name: "Chain up to the top" })).toContainText("Casey Lund");
  await status.getByRole("button", { name: "Undo" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Move undone" })).toBeVisible();
  await page.getByRole("combobox", { name: "Find a person" }).fill("Taylor");
  await page.getByRole("option", { name: /Taylor Moss/ }).click();
  await expect(page.getByRole("navigation", { name: "Chain up to the top" })).toContainText("Chris Boyd");
});

test("a drop on a person's own branch is refused", async ({ page }) => {
  await open(page);
  await box(page, "p-prod.akron").dragTo(box(page, "p-op.one"));
  await expect(page.getByRole("alert")).toContainText(/loop/i);
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("holding Alt while dropping adds a dotted line instead of moving", async ({ page }) => {
  await open(page);
  await page.keyboard.down("Alt");
  await box(page, "p-tech.two").dragTo(box(page, "p-qual.akron"));
  await page.keyboard.up("Alt");
  await expect(page.getByRole("status").filter({ hasText: "Dotted line added" })).toBeVisible();
  await expect(page.locator('[data-testid=org-chart]')).toContainText("Dotted: Avery Kim");
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("the keyboard has its own way: Move to… from the box menu, and arrow keys between boxes", async ({ page }) => {
  await open(page);
  await box(page, "p-sam.reyes").focus();
  await page.keyboard.press("ArrowDown");
  await expect(page.locator("[data-chart-box]:focus")).toHaveCount(1);
  await expect.poll(() => page.evaluate(() => document.activeElement?.getAttribute("data-position"))).not.toBe("p-sam.reyes");
  await box(page, "p-op.three").getByRole("button", { name: "Actions for Robin Sato" }).click({ force: true });
  await page.getByRole("menuitem", { name: "Move to…" }).click();
  const picker = page.getByRole("dialog");
  await picker.getByLabel("Search").fill("Taylor");
  await picker.getByRole("button", { name: /Taylor Moss/ }).click();
  await expect(page.getByRole("dialog")).toContainText("Robin Sato moves from Casey Lund to Taylor Moss.");
  await page.getByRole("dialog").getByRole("button", { name: "Move", exact: true }).click();
  await expect(page.getByRole("status").filter({ hasText: "Moved." })).toBeVisible();
});

test("Add dotted line… from the menu, and removing it", async ({ page }) => {
  await open(page);
  await box(page, "p-tech.two").getByRole("button", { name: "Actions for Harper Cole" }).click({ force: true });
  await page.getByRole("menuitem", { name: "Add dotted line…" }).click();
  const picker = page.getByRole("dialog");
  await picker.getByLabel("Search").fill("Cap launch");
  await picker.getByRole("button", { name: /Cap launch/ }).click();
  await expect(page.getByRole("status").filter({ hasText: "Dotted line added" })).toBeVisible();
  await expect(box(page, "p-tech.two")).toContainText("Dotted: Cap launch");
  await box(page, "p-tech.two").getByRole("button", { name: "Actions for Harper Cole" }).click({ force: true });
  await page.getByRole("menuitem", { name: /Remove dotted line: Cap launch/ }).click();
  await expect(box(page, "p-tech.two")).not.toContainText("Cap launch");
});
