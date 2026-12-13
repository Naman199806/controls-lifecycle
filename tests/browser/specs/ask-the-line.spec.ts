import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 186: "Ask the line" people trust. Mock project (offline web build, sample data): a cited answer with numbered
 * source chips that open the source, honest "no data" / "no source" / "AI is off" states, Right/Partly/Wrong feedback,
 * the last questions of the line, cancel on a slow answer, and suggested questions per role.
 */

const PERSONA_KEY = "cl.persona.v1";
const PERSONA_OF = { manager: "manager", maintenance: "maintenance", "line-owner": "engineer" } as const;

async function as(page: Page, role: keyof typeof PERSONA_OF) {
  await page.addInitScript(([pk, persona]) => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem(pk, JSON.stringify({ persona, home_line_id: "line-a1" }));
    window.sessionStorage.setItem("cl.test.seeded", "1");
  }, [PERSONA_KEY, PERSONA_OF[role]] as const);
}

const box = (page: Page) => page.getByRole("textbox", { name: /Ask about/ });
async function ask(page: Page, q: string) {
  await box(page).fill(q);
  await page.getByRole("button", { name: "Ask", exact: true }).click();
}
const sources = (page: Page) => page.getByRole("list", { name: "Sources" });

test.describe("ask the line @ 1440", () => {
  test("a cited answer shows numbered source chips, and a chip opens its source", async ({ page }) => {
    await as(page, "line-owner");
    await page.goto("/lines/line-a1/ask");
    await page.getByRole("button", { name: "Why was OEE down on Wednesday?" }).click();
    await expect(page.getByText(/OEE was 79\.4%/)).toBeVisible();
    const chips = sources(page).getByRole("link");
    expect(await chips.count()).toBeGreaterThan(1);
    await expect(chips.first()).toContainText(/^1/);
    const href = await chips.first().getAttribute("href");
    expect(href).toMatch(/^\/(lines|machines)\//);
    await chips.first().click();
    await expect(page).toHaveURL(new RegExp(href!.split("?")[0].replace(/\//g, "\\/")));
  });

  test("no data and no source say so plainly and say who to ask", async ({ page }) => {
    await as(page, "manager");
    await page.goto("/lines/line-a1/ask");
    await ask(page, "Why did the Labeller stop?");
    await expect(page.getByRole("heading", { name: "Not enough data on this machine yet" })).toBeVisible();
    await expect(page.locator("p", { hasText: /^Who to ask:/ })).toContainText(/line owner/i);
    await expect(sources(page)).toHaveCount(0);

    await ask(page, "Predict the weather next year");
    await expect(page.getByRole("heading", { name: "No source for this answer" })).toBeVisible();
    await expect(page.getByRole("link", { name: "See who is on this line" })).toHaveAttribute("href", "/lines/line-a1/members");
  });

  test("AI off says what still works", async ({ page }) => {
    await as(page, "line-owner");
    await page.goto("/lines/line-a1/ask");
    await ask(page, "Tell me about the night shift");
    await expect(page.getByText(/AI is off for this company/)).toBeVisible();
    await expect(page.getByText(/Still working/)).toBeVisible();
    await expect(sources(page).getByRole("link").first()).toBeVisible();
  });

  test("feedback: pick Wrong, add a note, send", async ({ page }) => {
    await as(page, "line-owner");
    await page.goto("/lines/line-a1/ask");
    await page.getByRole("button", { name: "Why was OEE down on Wednesday?" }).click();
    const group = page.getByRole("group", { name: "Rate this answer" });
    await expect(group.getByRole("button")).toHaveText(["Right", "Partly", "Wrong"]);
    const send = page.getByRole("button", { name: "Send feedback" });
    await expect(send).toHaveCount(0);
    await group.getByRole("button", { name: "Wrong" }).click();
    await expect(group.getByRole("button", { name: "Wrong" })).toHaveAttribute("aria-pressed", "true");
    await page.getByRole("textbox", { name: /What was off/ }).fill("The cap jams were Tuesday, not Wednesday.");
    await send.click();
    await expect(page.getByRole("status").filter({ hasText: /review queue/ })).toBeVisible();
  });

  test("history: the line's last questions can be re-opened without asking again", async ({ page }) => {
    await as(page, "line-owner");
    await page.goto("/lines/line-a1/ask");
    const recent = page.getByRole("list", { name: "Recent questions" });
    await expect(page.getByText("Nothing asked about this line yet.")).toBeVisible();
    await ask(page, "Why was OEE down on Wednesday?");
    await expect(page.getByText(/OEE was 79\.4%/)).toBeVisible();
    await ask(page, "Why did the Labeller stop?");
    await expect(page.getByRole("heading", { name: "Not enough data on this machine yet" })).toBeVisible();
    await expect(recent.getByRole("listitem")).toHaveCount(2);
    await expect(recent.getByRole("listitem").first()).toContainText("Labeller");
    await page.reload();
    await recent.getByRole("button", { name: /OEE down on Wednesday/ }).click();
    await expect(page.getByText(/Saved answer from/)).toBeVisible();
    await expect(page.getByText(/OEE was 79\.4%/)).toBeVisible();
    await page.getByRole("button", { name: "Ask again" }).click();
    await expect(page.getByText(/Saved answer from/)).toHaveCount(0);
    await expect(page.getByText(/OEE was 79\.4%/)).toBeVisible();
  });

  test("a slow answer can be cancelled", async ({ page }) => {
    await as(page, "line-owner");
    await page.goto("/lines/line-a1/ask");
    await ask(page, "Tell me slowly about the cap press");
    await expect(page.getByRole("status").getByText("Looking it up…")).toBeVisible();
    await page.getByRole("button", { name: "Cancel" }).click();
    await expect(page.getByRole("status")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Ask", exact: true })).toBeEnabled();      // the typed question is kept
  });

  test("suggested questions follow the role", async ({ page }) => {
    const first = async (role: keyof typeof PERSONA_OF) => {
      const p = await page.context().newPage();
      await as(p, role);
      await p.goto("/lines/line-a1/ask");
      const b = p.locator("button:not([data-testid=help-button])", { hasText: /\?$/ }).first();
      await expect(b).toBeVisible();
      const t = await b.innerText();
      await p.close();
      return t;
    };
    expect(await first("manager")).toBe("Why did Filler line 1 lose more time this week?");
    expect(await first("maintenance")).toBe("What usually fixes F-231 on the filler?");
    expect(await first("line-owner")).toBe("What should we fix first?");
  });
});
