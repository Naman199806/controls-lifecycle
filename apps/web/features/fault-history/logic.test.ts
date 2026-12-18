import assert from "node:assert/strict";
import { test } from "node:test";
import {
  backText, dayText, fixBody, fixProblem, fixSummary, matchFixes, minutesText, normaliseAlarm, normaliseCode, parsePartsText, statsText, toValues,
  type DemoFix,
} from "./logic";
import { validate } from "../../components/form/logic";
import { FIX_SCHEMA } from "./logic";

const fix = (i: number, o: Partial<DemoFix> = {}): DemoFix => ({
  id: `f${i}`, ticket_id: `t${i}`, ticket_number: 1000 + i, title: `Ticket ${i}`, rule: "machine_code", why: "", cause: "Fan seized", fix_text: "Replaced the fan",
  parts: ["22-FAN1"], minutes: 45, fixed_by: "Ana", fixed_at: `2026-11-${String(10 + i).padStart(2, "0")}T08:00:00Z`, href: `/tickets/t${i}`,
  machine_id: "m1", model: "PowerFlex 755", fault_code: "F004", alarm_text: null, ...o,
});

test("codes compare by letters and digits only; alarm text needs two words or a long single one", () => {
  assert.equal(normaliseCode("SRVO-062"), "SRVO062");
  assert.equal(normaliseCode(" srvo 062 "), "SRVO062");
  assert.equal(normaliseCode("  "), null);
  assert.equal(normaliseAlarm("Low  Air-Pressure!!"), "low air pressure");
  assert.equal(normaliseAlarm("Fault"), null);
  assert.equal(normaliseAlarm("Overtemperature"), "overtemperature");
});

test("rules apply in order: same machine and code, then same model and code, then alarm text; newest first inside a rule", () => {
  const fixes = [
    fix(1, { machine_id: "m9", fault_code: "F999", alarm_text: "Fan failure on drive" }),
    fix(2, { machine_id: "m2" }),
    fix(3, { fault_code: "f-004" }),
    fix(4, { fault_code: "F004" }),
  ];
  const got = matchFixes({ machineId: "m1", model: "PowerFlex 755", faultCode: "F004", alarmText: "fan  failure on drive" }, fixes);
  assert.deepEqual(got.map((g) => [g.id, g.rule]), [["f4", "machine_code"], ["f3", "machine_code"], ["f2", "model_code"]]);
  assert.equal(got[0].why, "Same machine, same fault code F004");
  assert.equal(got[2].why, "Same model (PowerFlex 755), same fault code F004");
  const alarm = matchFixes({ machineId: "m1", faultCode: null, alarmText: "Fan failure on drive" }, fixes);
  assert.deepEqual(alarm.map((g) => [g.id, g.rule]), [["f1", "alarm_text"]]);
});

test("at most three, the limit can only be lowered, a fix with nothing written and the ticket's own fix are left out", () => {
  const many = Array.from({ length: 8 }, (_, i) => fix(i + 1));
  assert.equal(matchFixes({ machineId: "m1", faultCode: "F004" }, many).length, 3);
  assert.equal(matchFixes({ machineId: "m1", faultCode: "F004" }, many, 1).length, 1);
  assert.equal(matchFixes({ machineId: "m1", faultCode: "F004" }, many, 99).length, 3);
  const some = [fix(1), fix(2, { cause: "", fix_text: "" }), fix(3)];
  assert.deepEqual(matchFixes({ ticketId: "t3", machineId: "m1", faultCode: "F004" }, some).map((g) => g.id), ["f1"]);
  assert.deepEqual(matchFixes({ machineId: "m1", faultCode: null, alarmText: null }, many), []);
  assert.deepEqual(matchFixes({ machineId: "m1", model: "PowerFlex 525", faultCode: "F004" }, [fix(1, { machine_id: "m2" })]), []);
});

test("minutes, parts, dates, repeat words and the skip count read plainly", () => {
  assert.equal(minutesText(45), "45 min");
  assert.equal(minutesText(65), "1 h 5 min");
  assert.equal(minutesText(120), "2 h");
  assert.equal(minutesText(null), null);
  assert.equal(fixSummary({ fix_text: "Replaced the fan", cause: "", parts: ["22-FAN1"], minutes: 45 }), "Replaced the fan · 22-FAN1 · 45 min");
  assert.equal(dayText("2026-11-12T08:00:00Z"), "12 Nov 2026");
  assert.equal(backText([9.5]), "9.5 days after the previous fix");
  assert.equal(backText([4, 9]), "4 and 9 days after the previous fix");
  assert.equal(backText([1]), "1 day after the previous fix");
  assert.equal(statsText({ closed: 9, written: 7, skipped: 1 }), "Fix written on 7 of 9 closed tickets, 1 skipped");
  assert.equal(statsText({ closed: 0, written: 0, skipped: 0 }), "No maintenance ticket was closed as fixed yet.");
});

test("close with a fix: the cause or the fix must be written, parts split and de-duplicated, minutes whole numbers", () => {
  assert.deepEqual(parsePartsText("2x 22-FAN1, contactor LC1D09; fuse\n22-fan1,"), ["2x 22-FAN1", "contactor LC1D09", "fuse", "22-fan1"]);
  assert.deepEqual(parsePartsText("22-FAN1, 22-fan1"), ["22-FAN1"]);
  const empty = { cause: "", fix_text: "", parts: "", minutes: "" };
  assert.match(fixProblem(empty) ?? "", /cause or what fixed it/);
  assert.equal(fixProblem({ ...empty, fix_text: "Reset" }), null);
  assert.equal(validate(FIX_SCHEMA, { ...empty, minutes: "4.5" }).minutes, "Enter whole minutes, like 45.");
  assert.equal(validate(FIX_SCHEMA, { ...empty, minutes: "45" }).minutes, undefined);
  assert.deepEqual(fixBody({ cause: " Fan ", fix_text: "", parts: "a, b", minutes: "30" }, "Ana"), { your_name: "Ana", cause: "Fan", fix_text: "", parts: ["a", "b"], minutes: 30 });
  assert.equal(fixBody(empty, "Ana").minutes, null);
  assert.deepEqual(toValues({ cause: "c", fix_text: "f", parts: ["a", "b"], minutes: null }), { cause: "c", fix_text: "f", parts: "a, b", minutes: "" });
});
