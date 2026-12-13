import { test } from "node:test";
import assert from "node:assert/strict";
import { completeness, critClass, fillBlanks, lineCompleteness, parseFaultCodesCsv, scoreLabel } from "./logic";
import type { MachineRecordData } from "./types";

const empty = (id = "m1"): MachineRecordData => ({ machine_id: id, contacts: [], documents: [], fault_codes: [] });
const doc = (kind: MachineRecordData["documents"][number]["kind"]) => ({ id: kind, kind, title: kind, link: "https://x.test/a", created_at: "2026-12-01T00:00:00Z" });

test("an empty record has nothing: 0 of 9, every item missing", () => {
  const c = completeness(empty());
  assert.equal(c.total, 9);
  assert.equal(c.done, 0);
  assert.equal(c.missing.length, 9);
  assert.equal(scoreLabel("Filler", c.done, c.total), "Filler: 0 of 9");
});

test("each item needs all of its parts", () => {
  const r: MachineRecordData = { ...empty(), vendor: "Krones", model: "Modulfill", catalog_number: " " };
  assert.equal(completeness(r).checks.find((c) => c.key === "vendor-model")!.done, false, "blank catalog number does not count");
  r.catalog_number = "MF-4";
  assert.equal(completeness(r).checks.find((c) => c.key === "vendor-model")!.done, true);
  r.year_built = 2016;
  assert.equal(completeness(r).checks.find((c) => c.key === "year-voltage")!.done, false, "year without voltage");
  r.voltage = "480 V";
  assert.equal(completeness(r).checks.find((c) => c.key === "year-voltage")!.done, true);
  r.controller = "ControlLogix 5580";
  assert.equal(completeness(r).checks.find((c) => c.key === "controller")!.done, false, "controller without firmware");
  r.contacts = [{ role: "oem", name: "Krones service" }];
  assert.equal(completeness(r).checks.find((c) => c.key === "contacts")!.done, false, "needs an internal owner too");
  r.contacts.push({ role: "internal_owner", name: "Erin" });
  assert.equal(completeness(r).checks.find((c) => c.key === "contacts")!.done, true);
});

test("documents count by kind: drawings or wiring, manual, PLC backup", () => {
  const r: MachineRecordData = { ...empty(), documents: [doc("wiring"), doc("photo")] };
  const keys = (x: MachineRecordData) => completeness(x).checks.filter((c) => c.done).map((c) => c.key);
  assert.deepEqual(keys(r), ["wiring"]);
  assert.deepEqual(keys({ ...r, documents: [doc("drawing"), doc("manual"), doc("plc_backup")] }), ["manual", "wiring", "plc-backup"]);
});

test("a full record is 9 of 9 with nothing missing", () => {
  const r: MachineRecordData = {
    ...empty(), vendor: "Krones", model: "M", catalog_number: "C", serial_number: "S", year_built: 2016, voltage: "480 V", controller: "CLX", firmware: "V33",
    contacts: [{ role: "oem", name: "A" }, { role: "internal_owner", name: "B" }], documents: [doc("manual"), doc("wiring"), doc("plc_backup")],
    fault_codes: [{ id: "1", code: "F1", meaning: "Jam" }],
  };
  const c = completeness(r);
  assert.deepEqual([c.done, c.total, c.missing.length], [9, 9, 0]);
});

test("criticality classes: 4-5 is A, 3 is B, the rest C", () => {
  assert.deepEqual([5, 4, 3, 2, 1, null, undefined].map(critClass), ["A", "A", "B", "C", "C", "C", "C"]);
});

test("line: class A machines first, then the least complete; totals add up", () => {
  const withVendor = { ...empty("b"), vendor: "V", model: "M", catalog_number: "C" };
  const l = lineCompleteness([
    { machine_id: "c", name: "Capper", criticality: 2, record: empty("c") },
    { machine_id: "b", name: "Bagger", criticality: 5, record: withVendor },
    { machine_id: "a", name: "Aligner", criticality: 5, record: empty("a") },
  ]);
  assert.deepEqual(l.machines.map((m) => m.name), ["Aligner", "Bagger", "Capper"], "A first; between equals, least complete first");
  assert.equal(l.machines[0].cls, "A");
  assert.deepEqual([l.done, l.total, l.complete], [1, 27, 0]);
  assert.equal(lineCompleteness([]).total, 0);
});

test("fault code CSV: header in any order, quotes, semicolons, bad rows reported", () => {
  const r = parseFaultCodesCsv('Meaning,Code,Usual fix,Source\n"Infeed jam, photo-eye",F-231,Clean the eye,Manual p.88\n,F-9,x,\nOverload,F-12,,\n');
  assert.deepEqual(r.rows.map((x) => [x.code, x.meaning, x.usual_fix, x.source]), [
    ["F-231", "Infeed jam, photo-eye", "Clean the eye", "Manual p.88"], ["F-12", "Overload", null, null]]);
  assert.deepEqual(r.errors, ["Row 3: needs a code and a meaning."]);
  const s = parseFaultCodesCsv("code;meaning\nE1;Over temperature");
  assert.deepEqual(s.rows, [{ code: "E1", meaning: "Over temperature", usual_fix: null, source: null }]);
  const noHeader = parseFaultCodesCsv("F1,Jam,Reset it,Manual\nF2,Stop");
  assert.equal(noHeader.rows.length, 2);
  assert.equal(noHeader.rows[0].usual_fix, "Reset it");
  assert.deepEqual(parseFaultCodesCsv("").rows, []);
  const big = parseFaultCodesCsv("code,meaning\n" + Array.from({ length: 600 }, (_, i) => `F${i},m`).join("\n"));
  assert.equal(big.rows.length, 500);
  assert.match(big.errors[0], /first 500/);
});

test("a photo proposal fills blanks only and never overwrites typed values", () => {
  const out = fillBlanks({ vendor: "Krones", serial_number: "", firmware: null } as Record<string, unknown>, { vendor: "Other", serial_number: "SN-1", firmware: "V3", voltage: "", model: undefined });
  assert.deepEqual(out, { serial_number: "SN-1", firmware: "V3" });
});
