import { test } from "node:test";
import assert from "node:assert/strict";
import { viewerFor, viewOf } from "../access/logic";
import { nextStep, STEPS, type StepKey } from "./logic";

const view = (o: Parameters<typeof viewerFor>[0]) => viewOf(viewerFor(o), { userId: "u", adminName: "Dana", visiblePeople: null });
const KEYS = Object.keys(STEPS) as StepKey[];

test("every step says what to do and points at a real page", () => {
  for (const key of KEYS) {
    const s = STEPS[key];
    assert.ok(s.label && s.href.startsWith("/") && s.doIt, key);
  }
});

test("an admin, and a viewer not yet known, get the button", () => {
  for (const key of KEYS) {
    assert.equal(nextStep(key, view({ admin: true })).can, true);
    assert.equal(nextStep(key, null).can, true);
  }
});

test("without the right to do it there is no button, only who can", () => {
  const tech = view({ department: "maintenance", level: "individual" });
  const blocked = KEYS.filter((k) => tech.pages[STEPS[k].page] !== "open");
  assert.ok(blocked.includes("importOrg"), "a technician cannot edit the org chart");
  for (const k of blocked) {
    const got = nextStep(k, tech);
    assert.equal(got.can, false);
    assert.match(got.ask, /Dana/);
  }
});

test("a page's own permission wins over the matrix", () => {
  assert.equal(nextStep("importOrg", view({ admin: true }), false).can, false);
});
