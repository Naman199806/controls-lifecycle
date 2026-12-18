import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 258: one calm inbox. Mock project (offline web build). Done and Snooze (buttons, keys e / s, swipe), repeats folded
 * into one row, group by line, quiet hours / off-shift (only safety and critical break through, with the reason), the daily
 * digest option, and a bell that counts only what needs me.
 *
 * The clock is fixed so shifts are deterministic: the mock line runs 06:00 to 22:00 UTC.
 */
const PERSONA_KEY = "cl.persona.v1";
const ON_SHIFT = "2026-12-08T16:00:00Z";
const OFF_SHIFT = "2026-12-08T23:30:00Z";

test.use({ timezoneId: "UTC" });

async function open(page: Page, at = ON_SHIFT) {
  await page.clock.setFixedTime(new Date(at));
  await page.addInitScript(([pk]) => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem(pk, JSON.stringify({ persona: "engineer", home_line_id: "line-a1" }));
    window.sessionStorage.setItem("cl.test.seeded", "1");
  }, [PERSONA_KEY] as const);
  await page.goto("/alerts/inbox");
  await expect(items(page).first()).toBeVisible();
}

const items = (page: Page) => page.getByTestId("inbox-item").filter({ visible: true });
const bell = (page: Page) => page.getByTestId("inbox-bell").filter({ visible: true });
const tab = (page: Page, name: RegExp) => page.getByRole("group", { name: "Show" }).getByRole("button", { name });
const countOf = async (page: Page) => Number((await bell(page).getByTestId("inbox-count").textContent().catch(() => "0")) ?? 0);
const jam = (page: Page) => items(page).filter({ hasText: "Filler 2 jam on Filler line 1" });

test.describe("one calm inbox @ 1440", () => {
  test("the same jam three times is one row with a count and when it started", async ({ page }) => {
    await open(page);
    await expect(jam(page)).toHaveCount(1);
    await expect(jam(page)).toContainText("×3 since 1:10 PM");
    await jam(page).getByRole("button", { name: "Show all 3" }).click();
    await expect(jam(page).getByTestId("group-members").getByRole("listitem")).toHaveCount(3);
  });

  test("done on a folded row finishes every repeat in it", async ({ page }) => {
    await open(page);
    const total = Number(/\((\d+)\)/.exec((await tab(page, /^Open/).textContent()) ?? "")![1]);
    await jam(page).getByRole("button", { name: /^Mark done/ }).click();
    await expect(jam(page)).toHaveCount(0);
    await expect(tab(page, /^Open/)).toHaveText(`Open (${total - 3})`);
    await expect(tab(page, /^Done/)).toHaveText("Done (3)");
  });

  test("group by line sections the list, repeats stay folded inside", async ({ page }) => {
    await open(page);
    await page.getByLabel("Group by").selectOption("line");
    const sections = page.getByRole("region", { name: /line|Whole plant/i });
    await expect(sections.first()).toBeVisible();
    await expect(page.getByRole("region", { name: "Filler line 1" }).getByTestId("inbox-item").filter({ hasText: "×3" })).toHaveCount(1);
  });

  test("snooze for an hour: the row leaves, the bell drops, Snoozed lists it with its time, Bring back returns it", async ({ page }) => {
    await open(page);
    const before = await countOf(page);
    const one = items(page).filter({ hasNotText: /FYI|×/ }).first();
    const text = (await one.locator("p").first().textContent())!;
    await one.getByRole("button", { name: /^Snooze/ }).click();
    await page.getByTestId("snooze-menu").getByRole("button", { name: "1 hour" }).click();
    await expect(items(page).filter({ hasText: text })).toHaveCount(0);
    expect(await countOf(page)).toBe(before - 1);

    await tab(page, /^Snoozed/).click();
    const row = items(page).filter({ hasText: text });
    await expect(row).toHaveCount(1);
    await expect(row.getByTestId("snoozed-until")).toContainText("5:00 PM");
    await row.getByRole("button", { name: /^Bring back/ }).click();
    await tab(page, /^Open/).click();
    await expect(items(page).filter({ hasText: text })).toHaveCount(1);
    expect(await countOf(page)).toBe(before);
  });

  test("snooze to a picked time refuses the past and takes a future time", async ({ page }) => {
    await open(page);
    const one = items(page).filter({ hasNotText: /FYI|×/ }).first();
    const text = (await one.locator("p").first().textContent())!;
    await one.getByRole("button", { name: /^Snooze/ }).click();
    const menu = page.getByTestId("snooze-menu");
    await menu.getByLabel("Pick a time").fill("2026-12-08T09:00");
    await menu.getByRole("button", { name: "Snooze", exact: true }).click();
    await expect(menu.getByRole("alert")).toContainText("future");
    await menu.getByLabel("Pick a time").fill("2026-12-09T09:00");
    await menu.getByRole("button", { name: "Snooze", exact: true }).click();
    await expect(items(page).filter({ hasText: text })).toHaveCount(0);
    await tab(page, /^Snoozed/).click();
    await expect(items(page).filter({ hasText: text }).getByTestId("snoozed-until")).toContainText("9:00 AM");
  });

  test("keys: j moves, e marks done, s opens snooze and Escape closes it", async ({ page }) => {
    await open(page);
    const first = items(page).first();
    await first.focus();
    await page.keyboard.press("j");
    await expect(items(page).nth(1)).toBeFocused();
    await page.keyboard.press("k");
    await expect(first).toBeFocused();

    await page.keyboard.press("s");
    await expect(page.getByTestId("snooze-menu")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("snooze-menu")).toHaveCount(0);

    const n = await items(page).count();
    const second = await items(page).nth(1).locator("p").first().textContent();
    await first.focus();
    await page.keyboard.press("e");
    await expect(items(page)).toHaveCount(n - 1 - (await first.getByRole("button", { name: "Show all 3" }).count() ? 2 : 0));
    // The person keeps their place: the next row has focus.
    await expect(items(page).filter({ hasText: second! })).toBeFocused();
  });

  test("keys do nothing while typing in a field", async ({ page }) => {
    await open(page);
    const one = items(page).first();
    await one.getByRole("button", { name: /^Snooze/ }).click();
    const n = await items(page).count();
    await page.getByTestId("snooze-menu").getByLabel("Pick a time").focus();
    await page.keyboard.press("e");
    await expect(items(page)).toHaveCount(n);
  });

  test("the bell counts what needs me; FYI items are listed but not counted", async ({ page }) => {
    await open(page);
    const total = await items(page).count();
    const fyi = await items(page).filter({ hasText: "FYI" }).count();
    expect(fyi).toBeGreaterThan(0);
    // One bell number per item that needs me; a folded repeat counts each of its items.
    const folded = await jam(page).count();
    expect(folded).toBe(1);
    await expect(bell(page).getByTestId("inbox-count")).toHaveText(String(total - fyi + 2));
  });

  test("off shift: only critical items are counted, the rest is held, and the row says why", async ({ page }) => {
    await open(page, OFF_SHIFT);
    await expect(page.getByTestId("quiet-note")).toContainText("off shift");
    const critical = items(page).filter({ has: page.getByText("Critical", { exact: true }) });
    await expect(critical.first()).toBeVisible();
    await expect(critical.first().getByTestId("delivery-why")).toContainText("Critical item: shown even though you are off shift");
    const held = items(page).filter({ hasNot: page.getByText("Critical", { exact: true }) }).filter({ hasNotText: "FYI" });
    await expect(held.first().getByTestId("delivery-why")).toContainText("Held while you are off shift");
    const counted = await critical.filter({ hasNotText: "FYI" }).count();
    // The folded jam counts its three items.
    await expect(bell(page).getByTestId("inbox-count")).toHaveText(String(counted + 2));
  });

  test("on shift nothing is held and nobody is told to wait", async ({ page }) => {
    await open(page);
    await expect(page.getByTestId("quiet-note")).toHaveCount(0);
    await expect(page.getByTestId("delivery-why")).toHaveCount(0);
  });

  test("daily digest on: what does not break through waits in one digest; show each item turns it off for the visit", async ({ page }) => {
    await open(page);
    await page.getByRole("button", { name: "Daily digest: off" }).click();
    await expect(page.getByRole("button", { name: "Daily digest: on" })).toBeVisible();
    await expect(page.getByTestId("inbox-digest")).toContainText("Your daily digest is on");
    // Critical items stay as rows; the bell counts only them.
    for (const row of await items(page).all()) await expect(row).toContainText("Critical");
    await page.getByTestId("inbox-digest").getByRole("button", { name: "Show each item" }).click();
    await expect(page.getByTestId("inbox-digest")).toHaveCount(0);
    expect(await items(page).count()).toBeGreaterThan(3);
  });
});

test.describe("one calm inbox @ phone", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

  test("swipe right marks done, swipe left opens snooze", async ({ page }) => {
    await open(page);
    const n = await items(page).count();
    const row = items(page).filter({ hasNotText: /×/ }).first();
    const text = (await row.locator("p").first().textContent())!;
    const box = (await row.boundingBox())!;
    const swipe = async (dx: number) => {
      await row.evaluate((el, d) => {
        const mk = (x: number) => new Touch({ identifier: 1, target: el, clientX: x, clientY: 200 });
        const x0 = 150;
        el.dispatchEvent(new TouchEvent("touchstart", { bubbles: true, touches: [mk(x0)], changedTouches: [mk(x0)] }));
        el.dispatchEvent(new TouchEvent("touchend", { bubbles: true, touches: [], changedTouches: [mk(x0 + d)] }));
      }, dx);
    };
    expect(box.width).toBeGreaterThan(200);
    await swipe(-120);
    await expect(page.getByTestId("snooze-menu")).toBeVisible();
    await page.getByTestId("snooze-menu").getByRole("button", { name: "Cancel" }).click();
    await swipe(10);                                        // a tap-sized move does nothing
    await expect(items(page)).toHaveCount(n);
    await swipe(140);
    await expect(items(page).filter({ hasText: text })).toHaveCount(0);
  });
});
