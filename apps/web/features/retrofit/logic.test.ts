import { test } from "node:test";
import assert from "node:assert/strict";
import {
  HEADER, defaultTagName, lcFirst, filenameFrom, firstChannel, firstOnCard, inputCards, outputFits, packRequest, shelfText, tagNameProblem,
  toBuy, typedSensor, emptyTyped,
} from "./logic";
import { MOCK_IO, MOCK_SENSORS, mockPack } from "./mock";
import type { BomLine } from "./types";

test("outputFits mirrors the IEC 61131-2 pairing", () => {
  assert.equal(outputFits("DI", "sinking", "pnp"), true);
  assert.equal(outputFits("DI", "sinking", "npn"), false);
  assert.equal(outputFits("DI", "sourcing", "npn"), true);
  assert.equal(outputFits("DI", "sink_source", "npn"), true);
  assert.equal(outputFits("DI", "sinking", "io_link"), true);
  assert.equal(outputFits("AI", "current_voltage", "analog_current"), true);
  assert.equal(outputFits("AI", "voltage", "analog_current"), false);
  assert.equal(outputFits("AI", "current_voltage", "pnp"), false);
  assert.equal(outputFits("DO", "sourcing", "pnp"), false);
});

test("firstChannel prefers a free channel that fits, then one to verify", () => {
  assert.deepEqual(firstChannel(MOCK_IO.cards, "pnp"), { card: "DI_Slot1", channel: 2, address: "Local:1:I.Data.2", status: "free" });
  assert.equal(firstChannel(MOCK_IO.cards, "npn")?.card, "DI_Slot6");
  assert.equal(firstChannel(MOCK_IO.cards, "analog_current")?.address, "Local:3:I.Ch1Data");
  const onlyVerify = MOCK_IO.cards.filter((c) => c.name === "DI_Slot4");
  assert.equal(firstChannel(onlyVerify, "pnp")?.status, "verify");
  assert.equal(firstChannel([], "pnp"), null);
});

test("inputCards and firstOnCard", () => {
  assert.ok(inputCards(MOCK_IO.cards).every((c) => c.signal === "DI" || c.signal === "AI"));
  const di1 = MOCK_IO.cards.find((c) => c.name === "DI_Slot1")!;
  assert.equal(firstOnCard(di1), 2);
  const di4 = MOCK_IO.cards.find((c) => c.name === "DI_Slot4")!;
  assert.equal(firstOnCard(di4), 0);
});

test("tag names follow the controller rules", () => {
  assert.equal(tagNameProblem(""), null);
  assert.equal(tagNameProblem("Cap_Height_OK"), null);
  for (const bad of ["1abc", "has space", "a__b", "trailing_", "x".repeat(41)]) assert.ok(tagNameProblem(bad), bad);
  assert.equal(defaultTagName("DI_Slot1", 2), "New_Sensor_DI_Slot1_2");
  assert.equal(defaultTagName("Rack 1/DI", 0), "New_Sensor_Rack_1_DI_0");
});

test("typedSensor validates the supply range", () => {
  assert.match(typedSensor(emptyTyped).error ?? "", /catalog number/);
  assert.match(typedSensor({ ...emptyTyped, catalog_number: "X", supply_min: "30", supply_max: "10" }).error ?? "", /minimum first/);
  assert.deepEqual(typedSensor({ ...emptyTyped, catalog_number: " ACME-1 " }).sensor?.supply_v, [10, 30]);
});

test("packRequest sends either a catalog sensor or a typed one", () => {
  assert.deepEqual(packRequest("DI_Slot1", 2, { catalog: "SYN-IME18-08P", output: "pnp" }, " "),
    { card: "DI_Slot1", channel: 2, sensor_catalog_number: "SYN-IME18-08P", sensor_output: "pnp", tag_name: null });
  const typed = typedSensor({ ...emptyTyped, catalog_number: "A" }).sensor!;
  assert.deepEqual(packRequest("DI_Slot1", 2, typed, "Tag_1"), { card: "DI_Slot1", channel: 2, sensor: typed, tag_name: "Tag_1" });
});

test("shelf text and quantity to buy", () => {
  const b = { qty: 2, on_shelf_qty: 5, shelf_locations: ["E-02"] } as BomLine;
  assert.equal(shelfText(b), "5 on the shelf (E-02)");
  assert.equal(toBuy(b), 0);
  assert.equal(shelfText({ ...b, on_shelf_qty: 0 }), "None on the shelf");
  assert.equal(toBuy({ ...b, on_shelf_qty: 0 }), 2);
});

test("filenameFrom reads Content-Disposition", () => {
  assert.equal(filenameFrom('attachment; filename="retrofit-DI_Slot1-ch2.pdf"', "x.pdf"), "retrofit-DI_Slot1-ch2.pdf");
  assert.equal(filenameFrom(null, "x.pdf"), "x.pdf");
});

test("mock pack carries the header, a cited check and a documentation-only note", () => {
  const pack = mockPack("m1", "Capper 1", { card: "DI_Slot1", channel: 2, sensor_catalog_number: MOCK_SENSORS.sensors[0].catalog_number, sensor_output: "pnp" });
  assert.equal(pack.header, HEADER);
  assert.ok(pack.checks.every((c) => c.source.length > 0));
  assert.equal(pack.plc_note.documentation_only, true);
  assert.match(pack.plc_note.text, /Alias for: Local:1:I.Data.2/);
  assert.equal(pack.bom[0].item, "sensor");
  const bad = mockPack("m1", "Capper 1", { card: "DI_Slot6", channel: 0, sensor_catalog_number: MOCK_SENSORS.sensors[0].catalog_number, sensor_output: "pnp" });
  assert.equal(bad.signal_ok, false);
  assert.throws(() => mockPack("m1", "Capper 1", { card: "DI_Slot1", channel: 0, sensor_catalog_number: "SYN-IME18-08P" }), /already used/);
});

test("lcFirst keeps acronyms", () => {
  assert.equal(lcFirst("Sinking input (pair with PNP sensors)"), "sinking input (pair with PNP sensors)");
  assert.equal(lcFirst(""), "");
});
