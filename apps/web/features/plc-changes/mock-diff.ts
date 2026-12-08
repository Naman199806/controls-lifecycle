/** Generated from packages/parser/tests/fixtures/plc_change_v1.L5X -> plc_change_v2.L5X with
 *  parser.formats.logic_diff (include_noise=True). Synthetic data only; offline mock mode. */
import type { AlarmChange, ModuleChange, RungChange, StructureChange, TagChange } from "./types";

export const MOCK_DIFF_BODY: {
  controller_before: string; controller_after: string; counts: Record<string, number>; noise: Record<string, number>;
  truncated: boolean; rungs: RungChange[]; tags: TagChange[]; modules: ModuleChange[]; alarms: AlarmChange[];
  structure: StructureChange[]; warnings: string[];
} = {
 "controller_before": "Capper_Cell",
 "controller_after": "Capper_Cell",
 "counts": {
  "rungs_added": 2,
  "rungs_removed": 1,
  "rungs_changed": 3,
  "tags_changed": 4,
  "presets_changed": 1,
  "setpoints_changed": 1,
  "io_changed": 3,
  "modules_changed": 2,
  "alarm_bits_changed": 3,
  "structure_changed": 1
 },
 "noise": {
  "comment_only": 2,
  "reordered": 1,
  "runtime_values": 2
 },
 "truncated": false,
 "rungs": [
  {
   "program": "MainProgram",
   "routine": "Faults",
   "kind": "rung",
   "change": "comment",
   "before_number": 1,
   "after_number": 1,
   "before_text": "XIC(Jam_Tmr.DN)ONS(Jam_ONS)OTL(Flt_Capper_Jam);",
   "after_text": "XIC(Jam_Tmr.DN)ONS(Jam_ONS)OTL(Flt_Capper_Jam);",
   "before_comment": "E-104 Capper jam",
   "after_comment": "E-104 Capper jam (latched until reset)",
   "noise": true,
   "alarm_related": false,
   "citation": "MainProgram/Faults rung 1"
  },
  {
   "program": "MainProgram",
   "routine": "Faults",
   "kind": "rung",
   "change": "moved",
   "before_number": 7,
   "after_number": 6,
   "before_text": "XIC(Flt_Guard)OTL(Flt_Guard_Latched);",
   "after_text": "XIC(Flt_Guard)OTL(Flt_Guard_Latched);",
   "before_comment": null,
   "after_comment": null,
   "noise": true,
   "alarm_related": false,
   "citation": "MainProgram/Faults rung 6 (was 7)"
  },
  {
   "program": "MainProgram",
   "routine": "Faults",
   "kind": "rung",
   "change": "changed",
   "before_number": 3,
   "after_number": 3,
   "before_text": "GRT(Torque_Raw,Torque_Limit)OTE(Flt_Overtorque);",
   "after_text": "XIC(Capper_Running)GRT(Torque_Raw,Torque_Limit)OTE(Flt_Overtorque);",
   "before_comment": "Overtorque",
   "after_comment": "Overtorque",
   "noise": false,
   "alarm_related": true,
   "citation": "MainProgram/Faults rung 3"
  },
  {
   "program": "MainProgram",
   "routine": "Faults",
   "kind": "rung",
   "change": "changed",
   "before_number": 5,
   "after_number": 5,
   "before_text": "XIC(Flt_Capper_Jam)OTE(Alarm[12]);",
   "after_text": "XIC(Flt_Capper_Jam)OTE(Alarm[14]);",
   "before_comment": null,
   "after_comment": null,
   "noise": false,
   "alarm_related": true,
   "citation": "MainProgram/Faults rung 5"
  },
  {
   "program": "MainProgram",
   "routine": "Faults",
   "kind": "rung",
   "change": "removed",
   "before_number": 9,
   "after_number": null,
   "before_text": "XIC(Flt_Capper_Jam)MOV(104,Alarm_Word);",
   "after_text": null,
   "before_comment": null,
   "after_comment": null,
   "noise": false,
   "alarm_related": true,
   "citation": "MainProgram/Faults rung 9 (removed)"
  },
  {
   "program": "MainProgram",
   "routine": "Faults",
   "kind": "rung",
   "change": "added",
   "before_number": null,
   "after_number": 9,
   "before_text": null,
   "after_text": "XIC(Flt_LowAir)OTE(Alarm[13]);",
   "before_comment": null,
   "after_comment": "E-300 low air to the HMI",
   "noise": false,
   "alarm_related": true,
   "citation": "MainProgram/Faults rung 9"
  },
  {
   "program": "MainProgram",
   "routine": "Hmi",
   "kind": "line",
   "change": "comment",
   "before_number": 0,
   "after_number": 0,
   "before_text": "(* HMI lamps *)",
   "after_text": "(* HMI lamps and beacons *)",
   "before_comment": "HMI lamps",
   "after_comment": "HMI lamps and beacons",
   "noise": true,
   "alarm_related": false,
   "citation": "MainProgram/Hmi line 0"
  },
  {
   "program": "MainProgram",
   "routine": "Hmi",
   "kind": "line",
   "change": "changed",
   "before_number": 2,
   "after_number": 2,
   "before_text": "Flt_LowAir := Air_Pressure < Air_Min; // E-300",
   "after_text": "Flt_LowAir := Air_Pressure < Air_Min - 0.2; // E-300",
   "before_comment": "E-300",
   "after_comment": "E-300",
   "noise": false,
   "alarm_related": true,
   "citation": "MainProgram/Hmi line 2"
  },
  {
   "program": "MainProgram",
   "routine": "Diag",
   "kind": "rung",
   "change": "added",
   "before_number": null,
   "after_number": 0,
   "before_text": null,
   "after_text": "XIC(S:FS)RES(Startup_Delay);",
   "before_comment": null,
   "after_comment": null,
   "noise": false,
   "alarm_related": false,
   "citation": "MainProgram/Diag rung 0"
  }
 ],
 "tags": [
  {
   "scope": "controller",
   "name": "Cap_Eye",
   "change": "changed",
   "field": "alias_for",
   "category": "io",
   "before": "Local:1:I.Data.5",
   "after": "Local:1:I.Data.6",
   "data_type": null,
   "noise": false
  },
  {
   "scope": "controller",
   "name": "Jam_Tmr",
   "change": "changed",
   "field": "PRE",
   "category": "preset",
   "before": "3000",
   "after": "1500",
   "data_type": "TIMER",
   "noise": false
  },
  {
   "scope": "controller",
   "name": "Jam_Tmr",
   "change": "changed",
   "field": "ACC",
   "category": "runtime",
   "before": "0",
   "after": "740",
   "data_type": "TIMER",
   "noise": true
  },
  {
   "scope": "controller",
   "name": "Torque_Limit",
   "change": "changed",
   "field": "value",
   "category": "setpoint",
   "before": "12.5",
   "after": "15.0",
   "data_type": "REAL",
   "noise": false
  },
  {
   "scope": "controller",
   "name": "Alarm_Word",
   "change": "changed",
   "field": "value",
   "category": "runtime",
   "before": "0",
   "after": "104",
   "data_type": "DINT",
   "noise": true
  },
  {
   "scope": "controller",
   "name": "Startup_Delay",
   "change": "added",
   "field": "tag",
   "category": "tag",
   "before": null,
   "after": "TIMER",
   "data_type": "TIMER",
   "noise": false
  }
 ],
 "modules": [
  {
   "name": "AI_Slot3",
   "change": "changed",
   "fields": {
    "firmware": [
     "3.001",
     "3.002"
    ]
   },
   "before": {
    "name": "AI_Slot3",
    "catalog_number": "1756-IF8",
    "series": "A",
    "vendor": "Rockwell Automation",
    "firmware": "3.001",
    "parent": "Local",
    "slot": 3,
    "address": null,
    "keying": null,
    "inhibited": false
   },
   "after": {
    "name": "AI_Slot3",
    "catalog_number": "1756-IF8",
    "series": "A",
    "vendor": "Rockwell Automation",
    "firmware": "3.002",
    "parent": "Local",
    "slot": 3,
    "address": null,
    "keying": null,
    "inhibited": false
   }
  },
  {
   "name": "DI_Slot4",
   "change": "added",
   "fields": {},
   "before": null,
   "after": {
    "name": "DI_Slot4",
    "catalog_number": "1756-IB16",
    "series": "A",
    "vendor": "Rockwell Automation",
    "firmware": "3.001",
    "parent": "Local",
    "slot": 4,
    "address": null,
    "keying": null,
    "inhibited": false
   }
  }
 ],
 "alarms": [
  {
   "operand": "Alarm[12]",
   "change": "removed",
   "citations": [
    "MainProgram/Faults rung 5 (before)"
   ]
  },
  {
   "operand": "Alarm[14]",
   "change": "added",
   "citations": [
    "MainProgram/Faults rung 5"
   ]
  },
  {
   "operand": "Alarm[13]",
   "change": "added",
   "citations": [
    "MainProgram/Faults rung 9"
   ]
  }
 ],
 "structure": [
  {
   "kind": "routine",
   "name": "MainProgram/Diag",
   "change": "added"
  }
 ],
 "warnings": []
};
