import { expect, test } from "@playwright/test";

/**
 * Nothing forgotten at shift change (brief 359), mock mode, sample data: safety is first and never blank, the lead picks
 * at most three things for the first hour and names who, a temporary repair stays until somebody closes it with a name
 * and a reason, and every open item says how long it has been carried. Nothing here writes to a plant system.
 */
const LINE = "/lines/line-a1";

for (const size of [{ width: 390, height: 844 }, { width: 768, height: 1024 }, { width: 1440, height: 900 }]) {
  test.describe(`handover @ ${size.width}`, () => {
    test.use({ viewport: size });

    test("safety, first hour, temporary repairs and how long", async ({ page }) => {
      await page.goto(`${LINE}/handover`);
      await page.getByRole("button", { name: "Draft handover for the last shift" }).click();
      const carry = page.getByTestId("carry");
      await expect(carry.getByTestId("safety-answer")).toContainText("Not answered yet");
      await expect(carry.getByRole("region").first()).toHaveAccessibleName("Safety");
      await expect(carry).toContainText(/open for \d+ shifts, since/);
      await carry.getByRole("button", { name: "None reported" }).click();
      await expect(carry.getByTestId("safety-answer")).toContainText("None reported");

      const first = carry.getByRole("region", { name: "First hour" });
      await expect(first).toContainText("safety first");
      await first.getByText("Pick for the first hour").click();
      await first.getByRole("checkbox").first().check();
      await first.getByLabel("Who does it").fill("Sample Raj");
      await first.getByRole("button", { name: "Save the first hour" }).click();
      await expect(first.getByTestId("picks")).toContainText("Sample Raj");

      const temporary = carry.getByRole("region", { name: "Temporary repairs" });
      await expect(temporary).toContainText("Cable tie holds the infeed sensor");
      await temporary.getByRole("button", { name: "Accept it as it is" }).click();
      const save = temporary.getByRole("button", { name: "Save and close it" });
      await temporary.getByLabel("Why is it accepted as it is?").fill("Holds well, checked");
      await temporary.getByLabel("Your name").fill("");
      await expect(save).toBeDisabled();
      await temporary.getByLabel("Your name").fill("Sample Ana");
      await save.click();
      await expect(temporary).toHaveCount(0);

      const repairs = carry.getByRole("region", { name: "Repairs saved this shift" });
      await expect(repairs).toContainText("not said");
      await repairs.getByRole("button", { name: "Temporary", exact: true }).click();
      await expect(repairs).toContainText("Temporary repair");
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
    });

    test("the line page lists the open temporary repair and the review says what waited too long", async ({ page }) => {
      await page.goto(LINE);
      await expect(page.getByTestId("temporary-repairs")).toContainText("open for 27 shifts");
      await page.goto(`${LINE}/review`);
      const review = page.getByTestId("carried-review");
      await expect(review).toContainText("Temporary repairs older than a week");
      await expect(review).toContainText("Open for more than five shifts");
      await expect(review).toContainText("Fit the new guard hinge");
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
    });
  });
}
