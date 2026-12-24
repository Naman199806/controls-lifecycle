/** Brief 329: the file says what it is, by fixed rules. Sample data, shaped like scripts/sample_plant. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { detectKind, FILE_KINDS, hrefFor, namesIn, suggestByName } from "./detect";
import { offer, take } from "./handoff";

const CASES: [string, string, string][] = [
  ["L3_Filler.L5X", "<RSLogix5000Content>", "rockwell_l5x"],
  ["L3_Labeler.aml", "<CAEXFile>", "siemens_aml"],
  ["L3_Capper_modules.csv", '"GX Works3 Module Configuration (sample)"\nProject: L3,,\n\nSlot,Module Type,Model Name,Points\n', "mitsubishi_gx"],
  ["PALLET_L3.LS", "/PROG  PALLET_L3", "robot_program"],
  ["CasePack_L3.mod", "MODULE CasePack_L3", "robot_program"],
  ["h.csv", "Date/Time,Code,Severity,Message\n", "robot_alarms"],
  ["d.csv", "Start Time,End Time,Machine,Line,Reason Code,Reason,Category\n", "mes_downtime"],
  ["p.csv", "Date,Shift,Line,Shift Start,Shift End,Good,Scrap,Ideal Cycle Time (s)\n", "mes_production"],
  ["a.csv", "ASSETNUM,DESCRIPTION,MANUFACTURER,MODEL,LOCATION,PRIORITY\n", "asset_register"],
  ["w.csv", "WONUM,REPORTDATE,ACTFINISH,ASSETNUM,WORKTYPE,FAILURECODE,DESCRIPTION,DOWNTIME\n", "work_orders"],
  ["s.csv", "Part Number,Description,Mfr,On Hand,Bin,Min,Unit Cost\n", "storeroom"],
  ["f.csv", "Timestamp,Product Temp [degC],Fill Pressure [bar]\n2026-11-02 06:00:00,4.06,2.114\n", "process_data"],
  ["m.csv", "ID,Name,Alarm text [en-US],Class,Trigger tag,Trigger bit\n", "hmi_alarm_map"],
  ["l.csv", "Date,Time,Msg Number,Message,Transition\n", "hmi_alarm_log"],
  ["pm.csv", "machine,title,kind,interval_days,interval_hours,failure_mode\n", "pm_tasks"],
  ["filler_manual.pdf", "%PDF-1.4", "manual"],
  ["SAMPLE_filler.step", "ISO-10303-21;", "machine_model"],
  ["L3_floor_plan.dxf", "  8\nMACHINES\n  8\nCONVEYORS\n", "floor_plan"],
  ["plant_floor_plan.dxf", "  8\r\nLINES\r\n  1\r\nJuice line 3\r\n", "plant_plan"],
];

test("every file kind of the sample plant is recognised, with a reason", () => {
  for (const [name, head, want] of CASES) {
    const got = detectKind(name, head);
    assert.equal(got?.kind, want, name);
    assert.ok(got!.why.length > 5, name);
  }
});

test("a file it cannot tell stays unknown", () => {
  assert.equal(detectKind("notes.csv", "one,two\n1,2\n"), null);
  assert.equal(detectKind("photo.zip", "PK"), null);
});

test("every kind says which screen reads it", () => {
  for (const k of FILE_KINDS) assert.ok(hrefFor(k.key, { plant: "p", line: "l", machine: "m" }).startsWith("/"), k.key);
  assert.equal(hrefFor("process_data", { machine: "m 1" }), "/machines/m%201/process");
});

test("line and machine names are read from the file's own columns", () => {
  const got = namesIn("mes_downtime", 'Start Time,Machine,Line\n1,Filler,"Line 3"\n2,Capper,"Line 3"\n3,,\n');
  assert.deepEqual(got, { lines: ["Line 3"], machines: ["Filler", "Capper"] });
  assert.deepEqual(namesIn("storeroom", "a,b\n1,2\n"), { lines: [], machines: [] });
});

test("the file name suggests a machine only when one stands out", () => {
  const ms = ["Filler", "Capper", "Palletizer robot", "Case packer robot"].map((name) => ({ id: name, name }));
  assert.equal(suggestByName("L3_Filler.L5X", ms), "Filler");
  assert.equal(suggestByName("PALLET_L3.LS", ms), "Palletizer robot");
  assert.equal(suggestByName("CasePack_L3.mod", ms), "Case packer robot");
  assert.equal(suggestByName("robot_backup.ls", ms), null);
});

test("a handed file is taken once, by the screen it was meant for", () => {
  const file = new File(["x"], "a.csv");
  offer("storeroom", file);
  assert.equal(take("assets"), null);
  assert.equal(take("storeroom"), file);
  assert.equal(take("storeroom"), null);
});
