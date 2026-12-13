import { expect, test } from "@playwright/test";
import path from "node:path";

/** Brief 189: /try on your own stop log. The file is read and worked out in the browser; no request carries it. */
const FIXTURE = path.resolve(__dirname, "../../../apps/web/features/try/fixtures/line-4-stops.csv");

test("/try offers sample data or my stop log, each labelled", async ({ page }) => {
  await page.goto("/try", { waitUntil: "networkidle" });
  await expect(page.getByRole("link", { name: "Use my stop log" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Explore with sample data" })).toBeVisible();
  await page.getByRole("link", { name: "Explore with sample data" }).click();
  await expect(page).toHaveURL(/\/try\/sample$/);
  await expect(page.getByTestId("source-label").filter({ hasText: "Sample data" })).toBeVisible();
  await page.getByRole("button", { name: "Open the sandbox" }).click();
  await expect(page.getByRole("button", { name: "Reset demo" })).toBeVisible();
  await page.getByRole("button", { name: "Reset demo" }).click();
  await expect(page.getByRole("button", { name: "Open the sandbox" })).toBeVisible();
});

test("a stop log goes to a one-page result, and no network request carries the file", async ({ page }) => {
  const sent: { url: string; method: string; body: string }[] = [];
  page.on("request", (r) => sent.push({ url: r.url(), method: r.method(), body: r.postData() ?? "" }));
  await page.goto("/try/mine", { waitUntil: "networkidle" }); // client component: wait for hydration before using the input
  await expect(page.getByTestId("source-label")).toHaveText("Nothing loaded yet");
  const before = sent.length;
  await page.getByLabel("Stop log file").setInputFiles(FIXTURE);

  const result = page.getByRole("region", { name: "Your result" });
  await expect(result).toBeVisible();
  await expect(result.getByText("Your file, not saved")).toBeVisible();
  await expect(result.getByText("Your data", { exact: true })).toBeVisible();
  await expect(page.getByTestId("source-label").first()).toHaveText("Your data");
  await expect(result.getByText("165", { exact: true })).toBeVisible();          // minutes lost
  await expect(result.getByText("23.6 min")).toBeVisible();                       // MTTR
  await expect(result.getByLabel("Biggest repeat loss")).toContainText("FILLER_01");
  await expect(result.getByLabel("Minutes lost per day").getByRole("listitem")).toHaveCount(4);
  const skipped = result.getByLabel("Skipped rows");
  await expect(skipped).toContainText("the same as row 5");
  await expect(skipped).toContainText("ends before it starts");
  await expect(skipped.getByRole("row")).toHaveCount(5); // header + 4

  // Fixing a column re-computes; the date order is a choice, not a guess.
  await page.getByLabel("Stop end", { exact: true }).selectOption({ label: "Not in my file" });
  await expect(page.getByRole("status")).toContainText("stop end or a duration");

  const after = sent.slice(before);
  const carrying = after.filter((r) => r.method !== "GET" || /FILLER_01|Bowl low level|line-4-stops/.test(r.url + r.body));
  expect(carrying, JSON.stringify(carrying)).toEqual([]);
});
