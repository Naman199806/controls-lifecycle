import { expect, test } from "@playwright/test";
import { WIDTHS, runJourney } from "../../journeys/journey";

/**
 * Brief 266, Controls and automation (docs/departments.md): a PLC change nobody asked for shows in What changed,
 * its program diff is read, and an engineering change request is raised for it and found in the change register.
 */
for (const size of WIDTHS) {
  test(`controls: PLC change, What changed, engineering change @ ${size.width}`, async ({ page }, info) => {
    await runJourney(page, info, "Controls department", size)(async (j) => {
      await j.as({ persona: "controls", home_line_id: "line-a1" });
      const main = page.getByRole("main").first();
      const title = "Re-approve capper program Capper_Cell_2026-12";

      await j.step("What changed lists a PLC change without a request", async () => {
        await j.start("/");
        await expect(page.getByRole("heading", { level: 1, name: "Controls queue" })).toBeVisible();
        await j.go(await j.sidebar(/^What changed/), /\/lines\/line-a1\/changes$/);
        await expect(page.getByRole("heading", { name: "PLC changes without an approved request" })).toBeVisible();
      });

      await j.step("Open the change: the program diff", async () => {
        await j.go(main.getByRole("link", { name: "See the change" }).first(), /\/machines\/m-filler\/changes\?change=chg-1$/, async () => {
          await expect(page.getByRole("heading", { name: /What changed · v1 → v2/ })).toBeVisible();
        });
      });

      await j.step("Raise an engineering change for it", async () => {
        await page.goBack();
        await j.go(main.getByRole("link", { name: "Request a change" }), /\/lines\/line-a1\/changes\/new$/);
        await main.getByLabel("Title").fill(title);
        await main.getByLabel("Why is it needed?").fill("The filler program changed without a request on file");
        await main.getByLabel("Risk notes").fill("Cap torque setpoint moved; no guarding affected");
        await main.getByLabel("Rollback plan").fill("Download v1 from the program history");
        await main.getByRole("checkbox", { name: "Filler F-12" }).check();
        await main.getByRole("button", { name: "Send for approval" }).click();
        await expect(page.getByRole("heading", { level: 1, name: "Change request" })).toBeVisible();
        await expect(page.getByRole("heading", { level: 2, name: title })).toBeVisible();
      });

      await j.step("It is in the change register, waiting for approval", async () => {
        await j.go(page.getByRole("link", { name: "All changes" }), /\/lines\/line-a1\/changes$/);
        await expect(main.getByRole("link", { name: new RegExp(title) })).toBeVisible();
      });
    });
  });
}
