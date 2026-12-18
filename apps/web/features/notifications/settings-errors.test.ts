import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { modeErrors, sameJson } from "./settings-errors";
import type { Modes } from "./logic";

const base = { modes: { in_app: "all", email: "assigned", sms: "off" }, phone: "" } as unknown as Modes;

describe("how I hear about it: errors sit on the field that is wrong", () => {
  it("is fine as it is", () => assert.deepEqual(modeErrors(base), {}));
  it("asks for the number when text is on", () => {
    assert.deepEqual(modeErrors({ ...base, modes: { ...base.modes, sms: "assigned" } } as Modes), { phone: "Add your mobile number to get text messages." });
  });
  it("checks the number's shape", () => assert.deepEqual(modeErrors({ ...base, phone: "555" }), { phone: "Your number looks like +15551234567." }));
  it("keeps the inbox on", () => assert.deepEqual(Object.keys(modeErrors({ ...base, modes: { ...base.modes, in_app: "off" } } as Modes)), ["in_app"]));
});
describe("unsaved check", () => {
  it("compares by value", () => { assert.ok(sameJson({ a: 1 }, { a: 1 })); assert.ok(!sameJson({ a: 1 }, { a: 2 })); });
});
