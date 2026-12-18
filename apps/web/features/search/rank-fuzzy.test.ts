import { test } from "node:test";
import assert from "node:assert/strict";
import { rankSearch, type SearchItem } from "./rank";

const items: SearchItem[] = [
  { kind: "machine", label: "Conveyor 3", sublabel: "Filler line 1", href: "/machines/c3" },
  { kind: "machine", label: "Cap press", sublabel: "Filler line 1", href: "/machines/press" },
  { kind: "machine", label: "Hydraulic unit", sublabel: "Press line", href: "/machines/hyd" },
  { kind: "catalog", label: "1756-L83E", sublabel: "Filler PLC cell", href: "/devices/d2" },
  { kind: "catalog", label: "22F-D013N104", sublabel: "PowerFlex 4M drive on Cap press", href: "/devices/d1", keywords: ["variable frequency drive"] },
  { kind: "fault", label: "F004", sublabel: "Drive overtemperature", href: "/machines/press/troubleshoot?code=F004", keywords: ["VFD overtemp"] },
  { kind: "book", label: "Filler line: Safety notes", sublabel: "Press the E-stop before clearing a jam", href: "/book/1", keywords: ["Press the E-stop before clearing a jam"] },
  { kind: "sop", label: "Reset the E-stop circuit", sublabel: "SOP · Filler line", href: "/lines/a/sops/1" },
  { kind: "person", label: "Dana Whitfield", sublabel: "Controls technician", href: "/people/u1" },
  { kind: "sop", label: "Pd checklist", href: "/lines/a/sops/2" },
];
const labels = (q: string) => rankSearch(items, q).map((r) => r.label);

test("a typo still finds the machine", () => {
  assert.equal(labels("convayor")[0], "Conveyor 3");
  assert.equal(labels("conveyer 3")[0], "Conveyor 3");
  assert.ok(labels("hydrulic").includes("Hydraulic unit"));
  assert.equal(labels("whitfeld")[0], "Dana Whitfield");
});

test("a typo in a catalog number or fault code still finds it", () => {
  assert.equal(labels("1756 L83F")[0], "1756-L83E");
  assert.equal(labels("1756-L38E")[0], "1756-L83E", "swapped digits");
});

test("a real match always outranks a typo", () => {
  const got = labels("press");
  assert.ok(got.indexOf("Cap press") < got.indexOf("Hydraulic unit"), "label match before a sublabel match");
  const typo = rankSearch([{ kind: "machine", label: "Prese", href: "/a" }, { kind: "machine", label: "Cap press", href: "/b" }], "press");
  assert.equal(typo[0].label, "Cap press");
});

test("short words do not get fuzzy matches", () => {
  assert.deepEqual(labels("pm"), [], "pm is not pd");
  assert.deepEqual(labels("e42"), []);
});

test("VFD and drive find each other", () => {
  const vfd = labels("vfd");
  assert.ok(vfd.includes("F004"), "keyword VFD");
  assert.ok(vfd.includes("22F-D013N104"), "'drive' in the sublabel and 'variable frequency drive' keyword");
  assert.ok(labels("drive").includes("F004"));
});

test("E-stop, estop, e stop and emergency stop are one thing", () => {
  for (const q of ["e-stop", "estop", "e stop", "emergency stop", "E-Stop reset"]) {
    assert.ok(labels(q).includes("Reset the E-stop circuit"), q);
  }
});

test("a typo is not enough to match a word that is not there", () => {
  assert.deepEqual(labels("zzzzzz"), []);
  assert.deepEqual(labels("welder"), []);
});
