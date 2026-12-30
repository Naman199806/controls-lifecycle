import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import en from "../../messages/beforevisit/en.json" with { type: "json" };
import es from "../../messages/beforevisit/es.json" with { type: "json" };
import { CITES, decide, EMPTY, FAMILIES, family, missing, type Answers, type Maker } from "./rules";

const REPO = join(import.meta.dirname, "..", "..", "..", "..");
const ready: Answers = { maker: "rockwell", model: "1769-L33ER", server: "none", port: "yes", approver: "Shop owner", pc: "yes", counter: "yes" };

test("known models are recognised as printed on the box", () => {
  const cases: [Maker, string, string][] = [
    ["rockwell", "1756-L83E", "logix-l8"], ["rockwell", "CompactLogix 5069-L306ER", "logix-compact"], ["rockwell", "1769-l33er", "logix-compact"],
    ["rockwell", "1756-L72", "logix-chassis"], ["rockwell", "2080-LC50-24QBB", "micro"], ["rockwell", "MicroLogix 1400 1766-L32BWA", "micro"],
    ["siemens", "S7-1200 CPU 1214C", "s7-1200"], ["siemens", "6ES7 214-1AG40-0XB0", "s7-1200"], ["siemens", "CPU 1515-2 PN", "s7-1500"],
    ["siemens", "CPU 315-2 PN/DP", "s7-300"], ["siemens", "LOGO! 8", "s7-small"], ["siemens", "S7-200 CPU 224", "s7-small"],
    ["mitsubishi", "R04CPU", "iq-r"], ["mitsubishi", "MELSEC R08 ENCPU", "iq-r"], ["mitsubishi", "FX5U-32MT/ES", "iq-f"],
    ["mitsubishi", "Q03UDECPU", "q-ethernet"], ["mitsubishi", "FX3U-32MR", "fx-old"],
  ];
  for (const [maker, model, id] of cases) assert.equal(family(maker, model)?.id, id, `${maker} ${model}`);
});

test("an unknown model is 'ask us', never a yes, whatever else is answered", () => {
  for (const [maker, model] of [["rockwell", ""], ["rockwell", "1769-L31"], ["siemens", "ET 200 something"], ["mitsubishi", "Q02HCPU"],
    ["mitsubishi", "1769-L33ER"], ["other", "NX102-9000"], ["unsure", "1769-L33ER"], ["", ""]] as const) {
    for (const server of ["none", "opcua", "mqtt"] as const) {
      const o = decide({ ...ready, maker, model, server });
      assert.equal(o.verdict, "ask", `${maker} ${model} ${server}`);
      assert.equal(o.route, null);
    }
  }
});

test("a yes needs a known model, a port, a PC and somebody who may say yes", () => {
  assert.equal(decide(ready).verdict, "can");
  for (const [change, key] of [[{ port: "no" }, "if_port_no"], [{ port: "unsure" }, "if_port_unsure"], [{ pc: "no" }, "if_pc"], [{ approver: "  " }, "if_approver"]] as const) {
    const o = decide({ ...ready, ...change });
    assert.equal(o.verdict, "can_if");
    assert.ok(o.conditions.some((c) => c.key === key), key);
  }
});

test("what must be switched on, and what we cannot read", () => {
  const s7 = decide({ ...ready, maker: "siemens", model: "CPU 1214C", counter: "no" });
  assert.equal(s7.verdict, "can_if");
  assert.deepEqual(s7.switchOn.map((l) => l.key), ["on_s7new"]);
  assert.ok(s7.cannot.some((l) => l.key === "no_counter"));
  assert.ok(s7.cannot.some((l) => l.key === "no_tag_list"));
  assert.equal(decide({ ...ready, maker: "mitsubishi", model: "FX5U-32MT/ES" }).verdict, "can_if");
  assert.equal(decide({ ...ready, model: "1756-L72" }).verdict, "can_if");
});

test("no driver is 'cannot today', unless a server already serves the values", () => {
  assert.equal(decide({ ...ready, model: "2080-LC50-24QBB" }).verdict, "cannot");
  const o = decide({ ...ready, model: "2080-LC50-24QBB", server: "opcua", port: "no" });
  assert.equal(o.verdict, "can_if");
  assert.equal(o.route, "opcua");
  assert.ok(!o.conditions.some((c) => c.key.startsWith("if_port")));
});

test("only the drivers we have are ever a way to read", () => {
  const routes = new Set(FAMILIES.map((f) => f.route).filter(Boolean));
  for (const r of routes) assert.ok(["logix", "s7new", "s7old", "mc"].includes(r!), r!);
});

test("at most eight questions, and the form says which are left", () => {
  assert.ok(Object.keys(EMPTY).length <= 8);
  assert.deepEqual(missing(EMPTY), ["maker", "server", "port", "pc", "counter"]);
  assert.deepEqual(missing(ready), []);
});

test("every rule cites a document and a heading that exist", () => {
  for (const { doc, heading } of Object.values(CITES)) {
    assert.ok(existsSync(join(REPO, doc)), doc);
    const headings = readFileSync(join(REPO, doc), "utf8").split(/\r?\n/).filter((l) => l.startsWith("#")).map((l) => l.replace(/^#+\s*(\d+\.\s*)?/, ""));
    assert.ok(headings.includes(heading), `${doc}: ${heading}`);
  }
});

test("every line a rule can produce has words in both languages", () => {
  const keys = new Set<string>();
  const models = ["1769-L33ER", "1756-L72", "2080-LC50", "CPU 1214C", "CPU 315", "R04CPU", "", "FX3U-32"];
  for (const maker of ["rockwell", "siemens", "mitsubishi"] as const) for (const model of models)
    for (const server of ["none", "opcua", "mqtt"] as const) for (const x of ["yes", "no", "unsure"] as const) {
      const o = decide({ maker, model, server, port: x, approver: x === "yes" ? "a" : "", pc: x, counter: x });
      for (const l of [...o.switchOn, ...o.conditions, ...o.cannot, ...(o.note ? [o.note] : [])]) keys.add(l.key);
      keys.add(`verdict_${o.verdict}`);
      if (o.route) keys.add(`route_${o.route}`);
    }
  for (const k of keys) for (const words of [en, es] as Record<string, string>[]) assert.ok(words[`beforevisit.${k}`], k);
  assert.deepEqual(Object.keys(en).sort(), Object.keys(es).sort());
});
