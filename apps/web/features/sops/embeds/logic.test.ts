import { test } from "node:test";
import assert from "node:assert/strict";
import { faultSop, machineSopRows, startLabel } from "./logic";
import type { SopMatch } from "../types";

const m = (id: string, title: string, fault_code: string | null, kind: "sop" | "opl" = "sop"): SopMatch =>
  ({ id, kind, title, fault_code, version: 1, match: fault_code ? "fault_code" : "machine", href: `/s/${id}`, phone_href: `/p/${id}` });

test("a fault opens the SOP written for its code, any spelling", () => {
  const list = [m("g", "General lubrication", null), m("a", "Clear the infeed jam", "E-415")];
  assert.equal(faultSop(list, "e415")?.id, "a");
  assert.equal(faultSop(list, "E-0415")?.id, "a");
  assert.equal(faultSop(list, "E-101"), null);
  assert.equal(faultSop(list, ""), null);
  assert.equal(faultSop(list, null), null);
});

test("start label names the kind and cuts long titles", () => {
  assert.equal(startLabel(m("a", "Clear the infeed jam", "E-415")), "Start SOP: Clear the infeed jam");
  assert.equal(startLabel(m("b", "Seal check", "E1", "opl")), "Start one-point lesson: Seal check");
  assert.equal(startLabel(m("c", "x".repeat(80), "E1")).length, "Start SOP: ".length + 60);
});

test("machine SOP list: fault-code SOPs first, then general, by title", () => {
  const rows = machineSopRows([m("1", "Zeta", null), m("2", "Beta", "F2"), m("3", "Alpha", null), m("4", "Gamma", "F1")]);
  assert.deepEqual(rows.map((r) => r.id), ["4", "2", "3", "1"]);
});
