import { test } from "node:test";
import assert from "node:assert/strict";
import {
  EFFECT_LABEL, ageText, codeProblem, conditionRows, deviceHref, energizedText, exportHelp, faultStateText, ioLine, liveHeadline,
  operandLabel, presetText, symbol, traceHref, troubleshootHref, valueText,
} from "./logic";
import { mockExplain, mockTrace, scenarioFrom } from "./mock";
import type { Operand } from "./types";

const NOW = Date.parse("2026-12-08T10:00:00Z");

function operand(extra: Partial<Operand>): Operand {
  return {
    text: "X", tag: "X", member: "", member_note: null, description: null, data_type: "BOOL", alias_chain: [], address: null,
    module: null, module_description: null, catalog_number: null, vendor: null, slot: null, preset: null, literal: null,
    system: false, value: null, value_ts: null, freshness: "not_live", ...extra,
  };
}

test("ladder symbols for contacts and coils, boxes for the rest", () => {
  assert.equal(symbol("XIC"), "] [");
  assert.equal(symbol("XIO"), "]/[");
  assert.equal(symbol("OTL"), "(L)");
  assert.equal(symbol("OTU"), "(U)");
  assert.equal(symbol("TON"), null);
  assert.equal(symbol(null), null);
});

test("operand labels, I/O line and presets", () => {
  const o = operand({ tag: "Jam_Tmr", member: ".DN", text: "Jam_Tmr.DN", data_type: "TIMER", preset: 3000 });
  assert.equal(operandLabel(o), "Jam_Tmr.DN");
  assert.equal(presetText(o), "Preset 3000 ms");
  assert.equal(presetText(operand({ data_type: "COUNTER", preset: 12 })), "Preset 12");
  assert.equal(presetText(operand({})), null);
  const io = operand({ address: "Local:1:I.Data.5", module: "DI_Slot1", catalog_number: "1756-IB16" });
  assert.equal(ioLine(io), "Local:1:I.Data.5 · DI_Slot1 · 1756-IB16");
  assert.equal(operandLabel(operand({ tag: null, text: "104" })), "104");
});

test("values: current with age, stale never shown as current, missing and not live", () => {
  const ts = new Date(NOW - 3000).toISOString();
  assert.equal(valueText(operand({ value: 1, value_ts: ts, freshness: "current" }), NOW), "= 1 · 3 s ago");
  assert.equal(valueText(operand({ value: 92.456, value_ts: ts, freshness: "current" }), NOW), "= 92.46 · 3 s ago");
  const old = new Date(NOW - 45_000).toISOString();
  const stale = valueText(operand({ value: 0, value_ts: old, freshness: "stale" }), NOW);
  assert.equal(stale, "Stale: 0 from 45 s ago");
  assert.ok(!stale!.startsWith("="));
  assert.equal(valueText(operand({ freshness: "missing" }), NOW), "No value yet");
  assert.equal(valueText(operand({ freshness: "not_live" }), NOW), null);
  assert.equal(ageText(125), "2 min");
  assert.equal(ageText(7200), "2 h");
});

test("export help puts this machine's vendor first", () => {
  assert.equal(exportHelp(["aml"])[0].vendor, "Siemens");
  assert.equal(exportHelp(["gxworks_csv"])[0].vendor, "Mitsubishi Electric");
  assert.equal(exportHelp([])[0].vendor, "Rockwell Automation");
  assert.equal(exportHelp(["aml"]).length, 3);
});

test("links prefill the code", () => {
  assert.equal(traceHref("m 1", "E-104"), "/machines/m%201/fault-trace?code=E-104");
  assert.equal(traceHref("m1", "E-200", "Flt_Guard"), "/machines/m1/fault-trace?code=E-200&tag=Flt_Guard");
  assert.equal(troubleshootHref("m1", "E 104"), "/machines/m1/troubleshoot?code=E%20104");
  assert.equal(deviceHref("d1"), "/devices/d1");
});

test("code validation", () => {
  assert.equal(codeProblem(" "), "Type the fault code the HMI shows.");
  assert.equal(codeProblem("x".repeat(81)), "Fault codes are at most 80 characters.");
  assert.equal(codeProblem("E-104"), null);
});

test("mock trace mirrors the rules: live, stale, no collector, ambiguous, not imported", () => {
  const t = mockTrace("m1", "Capper 1", "E-104");
  assert.equal(t.status, "ok");
  assert.equal(t.fault_active, true);
  assert.equal(faultStateText(t), "Fault bit is on");
  const rows = conditionRows(t);
  assert.equal(rows[0].condition.effect, "causing");
  const cap = rows.find((r) => r.operand?.tag === "Cap_Present")!;
  assert.equal(cap.condition.text, "XIO Cap_Present");
  assert.equal(cap.citation, "MainProgram/Faults rung 0");
  assert.match(liveHeadline(t), /^Live values: 4 current/);
  assert.equal(energizedText(t.upstream[0]), "Rung true");

  const stale = mockTrace("m1", "Capper 1", "E-104", "stale");
  const sc = conditionRows(stale).find((r) => r.operand?.tag === "Cap_Present")!;
  assert.equal(sc.condition.effect, "stale");
  assert.equal(sc.condition.passes, null);
  assert.equal(energizedText(stale.upstream[0]), "Unknown");
  assert.match(liveHeadline(stale), /2 stale \(older than 30 s\)/);

  const nolive = mockTrace("m1", "Capper 1", "E-104", "nolive");
  assert.equal(liveHeadline(nolive), "No collector connected: showing the logic only.");
  assert.equal(nolive.fault_active, null);
  assert.ok(conditionRows(nolive).every((r) => r.condition.effect === "unknown"));

  const amb = mockTrace("m1", "Capper 1", "E-200");
  assert.equal(amb.status, "ambiguous");
  assert.equal(amb.matches.length, 2);
  assert.equal(amb.tag, null);
  assert.equal(mockTrace("m1", "Capper 1", "X-1").status, "no_match");
  assert.equal(mockTrace("m1", "Capper 1", "E-104", "not_imported").status, "logic_not_imported");
  assert.equal(scenarioFrom("stale"), "stale");
  assert.equal(scenarioFrom("bogus"), "data");
});

test("effect labels say true/false in words, not only colour", () => {
  assert.equal(EFFECT_LABEL.causing, "True · passing");
  assert.equal(EFFECT_LABEL.blocking, "False · blocking");
});

test("mock explanation is labelled, cited, with lockout first and nothing unsafe", () => {
  const e = mockExplain("m1", mockTrace("m1", "Capper 1", "E-104"));
  assert.equal(e.label, "AI suggestion · needs review");
  assert.equal(e.safety[0].key, "loto");
  assert.ok(e.citations.includes("MainProgram/Faults rung 1"));
  const text = [e.summary, e.right_now, ...e.checks].join(" ").toLowerCase();
  for (const bad of ["force", "jumper", "bypass", "toggle", "online edit"]) assert.ok(!text.includes(bad), bad);
});
