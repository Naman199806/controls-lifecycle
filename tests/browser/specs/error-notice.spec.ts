import { expect, test } from "@playwright/test";
import { FAKE_API } from "../fixtures/demo-data";

/**
 * The web app is built with NEXT_PUBLIC_INGEST_URL pointing at a fake origin; Playwright answers it.
 * A forced 500 on /plants must show ErrorNotice with the plain message, and keep the code and request_id off the screen (brief 193).
 */
const CODE = "STORE_UNAVAILABLE";
const REQUEST_ID = "e2e-req-0000-forced-500";

test("ErrorNotice shows a plain message, no code or request_id, on a forced 500", async ({ page }) => {
  await page.route(`${FAKE_API}/**`, async (route) => {
    const req = route.request();
    const cors = {
      "access-control-allow-origin": "*",
      "access-control-allow-headers": "*",
      "access-control-allow-methods": "GET, POST, PUT, PATCH, DELETE, OPTIONS",
      "access-control-expose-headers": "X-Request-ID",
    };
    if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers: cors });
    const path = new URL(req.url()).pathname;
    // Keep the shell quiet: one tenant, nothing to review.
    if (path === "/tenants/me") {
      return route.fulfill({ status: 200, headers: cors, json: { items: [{ id: "t-e2e", name: "E2E Co.", role: "owner" }] } });
    }
    if (path.startsWith("/review/")) return route.fulfill({ status: 200, headers: cors, json: { items: [], next_cursor: null } });
    return route.fulfill({
      status: 500,
      headers: { ...cors, "X-Request-ID": REQUEST_ID },
      json: { detail: "Database unavailable", error: { code: CODE, message: "Database unavailable", request_id: REQUEST_ID } },
    });
  });

  await page.goto("/plants");
  const alert = page.getByRole("alert").filter({ hasText: "Database unavailable" }).first();
  await expect(alert).toBeVisible();
  await expect(alert).not.toContainText(CODE);
  await expect(alert).not.toContainText(REQUEST_ID);
  await expect(alert.getByRole("button", { name: "Copy details" })).toBeVisible();
  // Never a stack trace to the user.
  await expect(alert).not.toContainText(/Traceback|at .*\.tsx?:\d+/);
});
