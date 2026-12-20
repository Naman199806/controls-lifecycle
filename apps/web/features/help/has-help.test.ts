import assert from "node:assert/strict";
import { test } from "node:test";
import { hasHelp } from "./has-help";
import { HELP_PAGES, helpFor } from "./pages";

test("the light check agrees with helpFor on every written page and on pages without help", () => {
  const paths = [...HELP_PAGES.map((e) => e.route.replace(/\*/g, "x1")), "/login", "/", "/plants", "/lines/x1/handover", "/nope-not-a-page"];
  for (const p of paths) assert.equal(hasHelp(p), helpFor(p) !== null, p);
});
