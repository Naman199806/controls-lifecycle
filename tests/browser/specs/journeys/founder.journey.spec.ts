import { expect, test } from "@playwright/test";
import { WIDTHS, runJourney } from "../../journeys/journey";

/**
 * Journey 6, the founder (docs/journeys.md): the pipeline, a letter of intent, a case study draft.
 * The pipeline (brief 142) is not on main yet; the founder pages are reached from a bookmark (nothing links to them).
 */
for (const size of WIDTHS) {
  test(`founder @ ${size.width}`, async ({ page }, info) => {
    await runJourney(page, info, "Founder", size)(async (j) => {
      const main = page.getByRole("main");
      j.open("Pipeline", "No pipeline page on main: brief 142 adds /admin/pipeline. The deck counts come from Design partners for now.");
      j.open("Reach the founder pages", "Nothing in the app links to /admin/design-partners (platform admins only); the founder starts from a bookmark.");

      await j.step("Open Design partners from a bookmark: the counts for the deck", async () => {
        await j.start("/admin/design-partners");
        await expect(page.getByRole("heading", { level: 1, name: "Design partners" })).toBeVisible();
        const signed = main.getByText(/^\d+ signed LOIs?$/);
        await j.next(signed, "signed letters for the deck");
        const count = (await signed.innerText()).match(/\d+/)?.[0] ?? "";
        j.remember("Signed LOIs", count, "the deck line");
        const section = main.getByRole("heading", { name: /^Signed/ }).first();
        await expect(section).toBeVisible();
      });

      await j.step("Prepare a letter of intent", async () => {
        const start = main.getByRole("button", { name: "New letter of intent" }).first();
        await j.next(start);
        await start.click();
        const form = main.locator("form");
        await form.getByLabel("Plant", { exact: true }).fill("Riverbend Beverages, Plant 1");
        await form.getByLabel("Line for the pilot").fill("Filler line 2");
        await form.getByLabel("Contact name").fill("Sam Ortiz");
        await form.getByLabel("Contact email").fill("sam.ortiz@example.com");
        const save = form.getByRole("button", { name: /Save|Prepare|Create/ }).first();
        await j.next(save, "save the letter", j.phone ? "On a phone the letter form is long: the save button is under the targets and price." : undefined);
        await save.click();
        await expect(main.getByText("Riverbend Beverages, Plant 1").filter({ visible: true }).first()).toBeVisible();
        await j.shoot("loi");
      });

      await j.step("Open case studies from Settings", async () => {
        if (j.phone) await page.getByRole("button", { name: /^(Open menu|Menu|More)$/ }).first().click();
        // Brief 162: Settings sits in the Admin section, which starts shut unless the person is a known admin.
        const admin = page.getByRole("navigation", { name: "Primary" }).getByRole("button", { name: /^Admin/ });
        if ((await admin.getAttribute("aria-expanded")) === "false") await admin.click();
        await j.go(page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Settings" }), /\/settings\/team$/);
        await j.go(main.getByRole("link", { name: /^Case studies/ }), /\/settings\/case-studies$/, undefined,
          j.phone ? "On a phone Settings lists its 13 pages above the page itself; Case studies is 11th." : undefined);
      });

      await j.step("Draft a case study", async () => {
        const build = main.getByRole("button", { name: "Build a case study" }).first();
        await j.next(build);
        await build.click();
        await expect(main.getByText(/draft/i).filter({ visible: true }).first()).toBeVisible();
        await j.shoot("case-study");
      });
    });
  });
}
