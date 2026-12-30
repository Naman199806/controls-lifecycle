import { expect, test, type Page } from "@playwright/test";
import { isPublicRequest } from "../../../../apps/web/lib/api/public-requests";
import { as } from "./people";

/**
 * Brief 384: a page without the frame asks for nothing it may not have. Every public page is opened with nobody signed
 * in and every request it sends to the API must be on the list next to the client. Then a signed-in Home, where nothing
 * may be refused and no request may go out twice. Tokens are made-up sample words: the pages answer "not found".
 */
const API = process.env.STACK_API_URL ?? "http://127.0.0.1:8166";

const PUBLIC_PAGES = [
  "/login", "/before-visit", "/trust", "/try", "/unsubscribe?token=sample", "/unsubscribe/reports?token=sample",
  "/it-review/sample", "/trust/status/00000000-0000-0000-0000-000000000000", "/tickets/board/sample", "/tickets/guest/sample",
  "/screen/sample?t=sample", "/hmi/sample?t=sample", "/embed/line/sample?t=sample", "/embed/machine/sample?t=sample",
  "/settings/case-studies/approve?token=sample",
];

type Sent = { method: string; path: string };

function record(page: Page): Sent[] {
  const sent: Sent[] = [];
  page.on("request", (r) => {
    if (r.url().startsWith(API) && r.method() !== "OPTIONS") sent.push({ method: r.method(), path: r.url().slice(API.length) });
  });
  return sent;
}

/** Until nothing new has gone out for a second and a half: the frame's late parts have had their turn. */
async function settled(page: Page): Promise<void> {
  let last = Date.now();
  const sent = () => { last = Date.now(); };
  page.on("request", sent);
  await page.waitForLoadState("load");
  await expect.poll(() => Date.now() - last, { timeout: 15_000 }).toBeGreaterThan(1_500);
  page.off("request", sent);
}

for (const path of PUBLIC_PAGES) {
  test(`${path.split("?")[0]} asks only for what is listed, with nobody signed in`, async ({ page }) => {
    const sent = record(page);
    await page.goto(path);
    await settled(page);
    expect(sent.filter((r) => !isPublicRequest(r.method, r.path)).map((r) => `${r.method} ${r.path}`)).toEqual([]);
  });
}

test("Home, signed in: nothing is refused and nothing is asked twice", async ({ browser }) => {
  const { context, page } = await as(browser, "owner");
  const sent = record(page);
  const refused: string[] = [];
  page.on("response", (r) => { if (r.url().startsWith(API) && [401, 403].includes(r.status())) refused.push(`${r.status()} ${r.url().slice(API.length)}`); });
  await page.goto("/");
  await settled(page);
  const counts = new Map<string, number>();
  for (const r of sent) counts.set(`${r.method} ${r.path}`, (counts.get(`${r.method} ${r.path}`) ?? 0) + 1);
  expect([...counts].filter(([, n]) => n > 1)).toEqual([]);
  expect(refused).toEqual([]);
  expect(sent.length).toBeGreaterThan(0);
  await context.close();
});
