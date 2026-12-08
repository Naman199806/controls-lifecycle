import { test } from "node:test";
import assert from "node:assert/strict";
import { DEMO_PARTS, DEMO_TEMPLATES } from "./demo-data";
import {
  fieldError, formErrors, materialsFor, normalize, paramErrorsFrom, partStatus, rangeHint, sameParams, withDefaults,
} from "./logic";

const bracket = DEMO_TEMPLATES.items.find((t) => t.key === "sensor_bracket")!;
const spec = (name: string) => bracket.params.find((p) => p.name === name)!;

test("defaults fill every parameter of a template", () => {
  const p = withDefaults(bracket, { standoff: 55 });
  assert.equal(p.standoff, 55);
  assert.equal(p.sensor_thread, "M18");
  assert.equal(Object.keys(p).length, bracket.params.length);
});

test("field errors follow the template's range and type", () => {
  assert.equal(fieldError(spec("standoff"), 5), "At least 10 mm");
  assert.equal(fieldError(spec("standoff"), "abc"), "Enter a number");
  assert.equal(fieldError(spec("standoff"), ""), "Required");
  assert.equal(fieldError(spec("quantity"), 1.5), "Enter a whole number");
  assert.equal(fieldError(spec("sensor_thread"), "M10"), "Pick one of M8, M12, M18, M30");
  assert.equal(fieldError(spec("standoff"), "40"), null);
  assert.deepEqual(Object.keys(formErrors(bracket, withDefaults(bracket, { width: 999 }))), ["width"]);
});

test("normalize sends numbers for number fields and drops blanks", () => {
  const n = normalize(bracket, { standoff: "42.5", sensor_thread: "M12", width: "" });
  assert.equal(n.standoff, 42.5);
  assert.equal(n.sensor_thread, "M12");
  assert.equal("width" in n, false);
});

test("materials are filtered by process", () => {
  const printed = materialsFor(bracket, "3d_print").map((m) => m.key);
  assert.deepEqual(printed.sort(), ["pa12", "petg"]);
  assert.ok(materialsFor(bracket, undefined).length > printed.length);
});

test("helpers", () => {
  assert.ok(rangeHint(spec("standoff")).startsWith("10–200 mm"));
  assert.ok(sameParams({ a: 1 }, { a: "1" }));
  assert.ok(!sameParams({ a: 1 }, { a: 2, b: 1 }));
  assert.deepEqual(paramErrorsFrom({ errors: [{ param: "width", message: "too wide" }] }), { width: "too wide" });
  assert.deepEqual(paramErrorsFrom(null), {});
});

test("part status reads approved, failed checks and readiness", () => {
  const [approved, guard, clamp] = DEMO_PARTS;
  assert.deepEqual(partStatus(approved), { label: "Approved", tone: "success" });
  assert.deepEqual(partStatus(guard), { label: "Ready to approve", tone: "info" });
  assert.deepEqual(partStatus(clamp), { label: "1 check failed", tone: "danger" });
});

test("demo data never calls a part safe or compliant", () => {
  const text = JSON.stringify(DEMO_PARTS).toLowerCase()
    .replaceAll("not a safety-rated part", "").replaceAll("does not make it a compliant guard", "");
  assert.ok(!text.includes("safety-rated") && !text.includes("compliant"));
  const guard = DEMO_PARTS.find((p) => p.is_guard)!;
  assert.ok(guard.notes.some((n) => n.includes("qualified person")));
});
