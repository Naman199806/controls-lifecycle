import { test } from "node:test";
import assert from "node:assert/strict";
import {
  alarmSummary, controllerLabel, EMPTY_SECTION, faultCount, fmtAlarmTime, isEmpty, isRobotFile, kindLabel,
  latestAlarm, orderPrograms, severityLabel, severityTone,
} from "./logic";
import { isRobotMachine, mockRobotSection, SAMPLE_ROBOT } from "./mock";
import type { RobotProgram } from "./types";
import type { Machine } from "../../lib/types";

const prog = (name: string, kind: string, vendor = "ABB"): RobotProgram =>
  ({ vendor, name, kind, module: null, comment: null, line_count: 0, motion_count: 0, io_count: 0, calls: [], file: null });

test("robot file types by extension, case-insensitive", () => {
  for (const f of ["PICK.LS", "summary.dg", "Main.mod", "x.MODX", "BASE.SYS"]) assert.ok(isRobotFile(f), f);
  for (const f of ["c.L5X", "alarms.csv", "a.aml", "PICK.TP"]) assert.ok(!isRobotFile(f), f);
});

test("severity tones and labels; colour is never the only signal", () => {
  assert.equal(severityTone("fault"), "danger");
  assert.equal(severityTone("warning"), "accent");
  assert.equal(severityTone("info"), "info");
  assert.equal(severityTone("odd"), "neutral");
  assert.deepEqual(["fault", "warning", "info", "x"].map(severityLabel), ["Fault", "Warning", "Info", "Unknown"]);
});

test("main first, then programs/procedures by vendor and name, traps and functions last", () => {
  const ordered = orderPrograms([prog("trStop", "trap"), prog("PickPart", "procedure"), prog("Calc", "function"),
    prog("main", "procedure"), prog("PICK", "program", "FANUC"), prog("approach", "procedure")]);
  assert.deepEqual(ordered.map((p) => p.name), ["main", "approach", "PickPart", "PICK", "Calc", "trStop"]);
});

test("summary helpers", () => {
  assert.equal(controllerLabel(SAMPLE_ROBOT.controllers[0]), "FANUC R-30iB Plus");
  assert.equal(faultCount(SAMPLE_ROBOT), 9);
  assert.equal(alarmSummary(SAMPLE_ROBOT), "9 faults, 5 warnings");
  assert.equal(alarmSummary(EMPTY_SECTION), "none");
  assert.equal(latestAlarm(SAMPLE_ROBOT)?.code, "INTP-105");
  assert.equal(latestAlarm(EMPTY_SECTION), null);
  assert.ok(isEmpty(EMPTY_SECTION) && !isEmpty(SAMPLE_ROBOT));
  assert.equal(kindLabel("trap"), "Trap");
  assert.equal(fmtAlarmTime("2026-12-02T06:30:00Z"), "Dec 2, 2026, 6:30 AM UTC");
  assert.equal(fmtAlarmTime("bad"), "bad");
});

test("mock data only for robot machines", () => {
  const m = (category: string) => ({ id: "m", category } as unknown as Machine);
  assert.ok(isRobotMachine(m("robot_cell")) && isRobotMachine(m("material_handling")));
  assert.ok(!isRobotMachine(m("compressor")));
  assert.equal(mockRobotSection(m("compressor")), EMPTY_SECTION);
  assert.equal(mockRobotSection(m("robot_cell")), SAMPLE_ROBOT);
});
