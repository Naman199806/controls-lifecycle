import { test } from "node:test";
import assert from "node:assert/strict";
import {
  FIELDS, derivedResponseMs, emptyForm, formFromRequirement, isEmptyRequirement, leadTimeText, optionLabel, quotesByField,
  optionsFor, requirementFromForm, scorePercent, shelfText, splitChecks,
} from "./logic";
import { DEMO_TEXT, mockMatch, mockPropose, scenarioFrom } from "./mock";

test("form round-trips a requirement, booleans as yes/blank", () => {
  const req = { clear_objects: true, supply_v: 24, supply_type: "DC" as const, output: "pnp" as const, washdown: false };
  const form = formFromRequirement(req);
  assert.equal(form.clear_objects, "yes");
  assert.equal(form.supply_v, "24");
  assert.equal(form.washdown, "");
  const back = requirementFromForm(form);
  assert.deepEqual(back.errors, {});
  assert.deepEqual(back.requirement, { clear_objects: true, supply_v: 24, supply_type: "DC", output: "pnp" });
});

test("form validation: numbers, positives, temperature order", () => {
  const form = { ...emptyForm(), supply_v: "abc", object_gap_mm: "-5", ambient_min_c: "60", ambient_max_c: "-10" };
  const { errors, requirement } = requirementFromForm(form);
  assert.equal(errors.supply_v, "Enter a number");
  assert.equal(errors.object_gap_mm, "Must be above zero");
  assert.equal(errors.ambient_min_c, "Above the max");
  assert.equal(requirement.supply_v, undefined);
  assert.equal(requirementFromForm({ ...emptyForm(), ambient_min_c: "-20" }).requirement.ambient_min_c, -20);
  assert.equal(requirementFromForm({ ...emptyForm(), sensing_range_mm: "1,5" }).requirement.sensing_range_mm, 1.5);
});

test("empty requirement and derived response", () => {
  assert.ok(isEmptyRequirement({}));
  assert.ok(isEmptyRequirement({ washdown: false, output: null }));
  assert.ok(!isEmptyRequirement({ supply_v: 24 }));
  assert.equal(derivedResponseMs(2, 50), 12.5);
  assert.equal(derivedResponseMs(null, 50), null);
  assert.equal(derivedResponseMs(0, 50), null);
});

test("every requirement field has form metadata", () => {
  assert.equal(new Set(FIELDS.map((f) => f.name)).size, 15);
});

test("labels and small text helpers", () => {
  assert.equal(optionLabel("io_link"), "IO-Link");
  assert.equal(optionLabel("retroreflective_clear"), "Retroreflective, clear objects");
  assert.equal(optionLabel("something_new"), "something new");
  assert.equal(leadTimeText(null), "Lead time not known");
  assert.equal(leadTimeText(1), "1 day lead time");
  assert.equal(leadTimeText(10), "10 days lead time");
  assert.equal(shelfText({ on_shelf_qty: 0, shelf_locations: [] }), null);
  assert.equal(shelfText({ on_shelf_qty: 2, shelf_locations: ["Main stores"] }), "2 on your shelf · Main stores");
  assert.equal(scorePercent({ score: 70, max_score: 85 }), 82);
  assert.equal(scorePercent({ score: 0, max_score: 0 }), 0);
});

test("mock proposal quotes the demo text", () => {
  const p = mockPropose(DEMO_TEXT);
  const q = quotesByField(p);
  assert.equal(p.requirement.supply_v, 24);
  assert.equal(p.requirement.output, "pnp");
  assert.equal(p.requirement.connector, "m12");
  assert.equal(p.requirement.washdown, true);
  assert.equal(q.clear_objects?.quote, "clear PET bottle");
  for (const f of p.fields) assert.ok(DEMO_TEXT.toLowerCase().includes(f.quote.toLowerCase()), f.quote);
  assert.throws(() => mockPropose("   "));
});

test("mock match mirrors the rule: shelf and installed base first, Discontinued record excluded", () => {
  const r = mockMatch(mockPropose(DEMO_TEXT).requirement, "plant-bottling");
  assert.deepEqual(r.best.map((b) => b.catalog_number), ["SYN-WLG16-C69", "SYN-O5G-CLR", "SYN-U-GAGE-T18"]);
  assert.equal(r.effective.max_response_ms, 12.5);
  assert.deepEqual(r.on_shelf, ["SYN-O5G-CLR"]);
  const pz = r.excluded.find((e) => e.catalog_number === "SYN-PZ-CLRW");
  assert.equal(pz?.lifecycle_from, "plant record");
  const npn = r.excluded.find((e) => e.catalog_number === "SYN-E3Z-CLR");
  assert.deepEqual(npn?.failed.map((f) => f.field), ["output"]);
  const { hard, soft } = splitChecks(r.best[0].checks);
  assert.ok(hard.every((c) => c.passed));
  assert.equal(soft.reduce((n, c) => n + c.points, 0), r.best[0].score);
  assert.ok(!JSON.stringify(r).toLowerCase().includes("compatible"));
});

test("mock match without a plant and with nothing stated", () => {
  const r = mockMatch({ sensing: "inductive", supply_v: 24 }, null);
  assert.equal(r.plant_name, null);
  assert.ok(r.best.every((b) => b.category === "inductive"));
  assert.throws(() => mockMatch({}, null));
  assert.equal(scenarioFrom("error"), "error");
  assert.equal(scenarioFrom("weird"), "data");
});

test("optionsFor drops repeats (the live API lists a sensing type once per catalog family)", () => {
  const opts = { sensing: ["inductive", "capacitive", "inductive", "ultrasonic", "capacitive"] } as unknown as Parameters<typeof optionsFor>[0];
  assert.deepEqual(optionsFor(opts, "sensing"), ["inductive", "capacitive", "ultrasonic"]);
  assert.deepEqual(optionsFor(null, "sensing"), []);
});
