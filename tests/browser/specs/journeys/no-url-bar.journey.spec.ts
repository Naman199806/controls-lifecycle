import { expect, test } from "@playwright/test";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

/**
 * Brief 144 rule "no step needs the URL bar": a journey opens one address with `j.start` (a bookmark, the link in an
 * alert) and reaches every later page by clicking. This guards the specs themselves: no `page.goto` in a journey.
 */
test("journeys open one address and click the rest", () => {
  const dir = __dirname;
  const specs = readdirSync(dir).filter((f) => f.endsWith(".journey.spec.ts") && !f.startsWith("no-url-bar"));
  expect(specs.length).toBeGreaterThanOrEqual(6);
  for (const f of specs) {
    const src = readFileSync(join(dir, f), "utf8");
    expect(src, `${f} types an address`).not.toMatch(/\.goto\(/);
    expect(src.match(/j\.start\(/g)?.length ?? 0, `${f} opens exactly one address`).toBe(1);
  }
});
