/** Sample-mode day-one report (brief 118): the real API output for the synthetic ugly fixtures in tests/fixtures/messy
 *  (cmms_export_ugly.csv + spares_ugly.csv on a synthetic Line 2), generated once from api.routes.day_one.build_day_one.
 *  Nothing here is customer data. */
import type { DayOne } from "./day-one-types";

export const DEMO_MACHINES = [{ id: "m-c2", name: "Conveyor 2" }, { id: "m-f1", name: "Filler 1" }, { id: "m-r4", name: "Robot 4" }, { id: "m-r5", name: "Robot 5" }];

export const DEMO_DAY_ONE: DayOne = {
 "line_id": "00000000-0000-4000-8000-0000000000d1",
 "line": "Line 2",
 "plant": "Synthetic Foods (sample)",
 "as_of": "2026-12-08",
 "cost_per_hour": 25000.0,
 "cost_source": "Plant finance",
 "headline": {
  "template_id": "obsolete_no_spare_and_faults",
  "text": "1 discontinued or end-of-life part with no spare on a line that costs $25K an hour, and repeat faults cost 7.8 hours ($193.8K) in the last 90 days."
 },
 "history": {
  "first": "2026-10-05",
  "days": 64,
  "enough": false,
  "template_id": "short",
  "text": "The work-order history covers 64 days before 2026-12-08 (from 2026-10-05); a full baseline needs 90. The report uses those 64 days."
 },
 "parts": {
  "checked": true,
  "installed": 2,
  "no_spare": 1,
  "unknown": 2,
  "rows": [
   {
    "device_id": "d1",
    "machine_id": "m-f1",
    "machine": "Filler 1",
    "device_name": "ENET_1",
    "catalog_number": "1756-ENBT",
    "lifecycle_status": "discontinued",
    "lifecycle_source": "https://example.test/lc",
    "spares_on_shelf": 0,
    "evidence": [
     "device:d1"
    ],
    "spare_evidence": [
     "spares:r7"
    ]
   },
   {
    "device_id": "d0",
    "machine_id": "m-f1",
    "machine": "Filler 1",
    "device_name": "Filler_Line3",
    "catalog_number": "1756-L61",
    "lifecycle_status": "end_of_life",
    "lifecycle_source": "https://example.test/lc",
    "spares_on_shelf": 1,
    "evidence": [
     "device:d0"
    ],
    "spare_evidence": [
     "spares:r5"
    ]
   }
  ],
  "no_spare_evidence": [
   "device:d1"
  ]
 },
 "faults": {
  "window_days": 90,
  "since": "2026-09-09",
  "until": "2026-12-08",
  "failures": 12,
  "rows": [
   {
    "machine_id": "m-r4",
    "machine": "Robot 4",
    "fault": "SRVO-062",
    "label": "SRVO-062",
    "basis": "fault_code_in_text",
    "occurrences": 3,
    "hours_lost": 5.0,
    "cost": 125000,
    "without_downtime": 0,
    "first_opened": "2026-10-05",
    "last_opened": "2026-11-30",
    "parts": [],
    "suggested_code": null,
    "evidence": [
     "work_order:r8",
     "work_order:r7",
     "work_order:r6"
    ]
   },
   {
    "machine_id": "m-f1",
    "machine": "Filler 1",
    "fault": "comms loss hmi",
    "label": "comms loss hmi",
    "basis": "description",
    "occurrences": 3,
    "hours_lost": 2.25,
    "cost": 56250,
    "without_downtime": 0,
    "first_opened": "2026-10-28",
    "last_opened": "2026-12-02",
    "parts": [],
    "suggested_code": "COMMS-LOSS-HMI",
    "evidence": [
     "work_order:r11",
     "work_order:r10",
     "work_order:r9"
    ]
   },
   {
    "machine_id": null,
    "machine": "Ghost Wrapper",
    "fault": "film break",
    "label": "film break",
    "basis": "description",
    "occurrences": 2,
    "hours_lost": 0.5,
    "cost": 12500,
    "without_downtime": 0,
    "first_opened": "2026-11-18",
    "last_opened": "2026-11-28",
    "parts": [],
    "suggested_code": "FILM-BREAK",
    "evidence": [
     "work_order:r22",
     "work_order:r21"
    ]
   }
  ],
  "total_hours": 7.75,
  "total_cost": 193750
 },
 "machines_applied": [
  {
   "raw": "Conveyr 2",
   "normalised": "conveyor 2",
   "status": "auto",
   "machine_id": "m-c2",
   "machine": "Conveyor 2",
   "score": 1.0,
   "candidates": [
    {
     "machine_id": "m-c2",
     "machine": "Conveyor 2",
     "score": 1.0
    }
   ],
   "rows": 1,
   "impact_hours": 2.5,
   "impact_cost": 62500
  },
  {
   "raw": "FILLER-01",
   "normalised": "filler 1",
   "status": "auto",
   "machine_id": "m-f1",
   "machine": "Filler 1",
   "score": 1.0,
   "candidates": [
    {
     "machine_id": "m-f1",
     "machine": "Filler 1",
     "score": 1.0
    }
   ],
   "rows": 1,
   "impact_hours": 1.0,
   "impact_cost": 25000
  },
  {
   "raw": "Filler 1",
   "normalised": "filler 1",
   "status": "auto",
   "machine_id": "m-f1",
   "machine": "Filler 1",
   "score": 1.0,
   "candidates": [
    {
     "machine_id": "m-f1",
     "machine": "Filler 1",
     "score": 1.0
    }
   ],
   "rows": 2,
   "impact_hours": 0.75,
   "impact_cost": 18750
  },
  {
   "raw": "Fillr #1",
   "normalised": "filler 1",
   "status": "auto",
   "machine_id": "m-f1",
   "machine": "Filler 1",
   "score": 1.0,
   "candidates": [
    {
     "machine_id": "m-f1",
     "machine": "Filler 1",
     "score": 1.0
    }
   ],
   "rows": 1,
   "impact_hours": 0.5,
   "impact_cost": 12500
  },
  {
   "raw": "RBT5",
   "normalised": "robot 5",
   "status": "auto",
   "machine_id": "m-r5",
   "machine": "Robot 5",
   "score": 1.0,
   "candidates": [
    {
     "machine_id": "m-r5",
     "machine": "Robot 5",
     "score": 1.0
    }
   ],
   "rows": 1,
   "impact_hours": 0.33,
   "impact_cost": 8250
  },
  {
   "raw": "ROBOT-04",
   "normalised": "robot 4",
   "status": "auto",
   "machine_id": "m-r4",
   "machine": "Robot 4",
   "score": 1.0,
   "candidates": [
    {
     "machine_id": "m-r4",
     "machine": "Robot 4",
     "score": 1.0
    }
   ],
   "rows": 1,
   "impact_hours": 1.5,
   "impact_cost": 37500
  },
  {
   "raw": "Rbt 4",
   "normalised": "robot 4",
   "status": "auto",
   "machine_id": "m-r4",
   "machine": "Robot 4",
   "score": 1.0,
   "candidates": [
    {
     "machine_id": "m-r4",
     "machine": "Robot 4",
     "score": 1.0
    }
   ],
   "rows": 1,
   "impact_hours": 2.0,
   "impact_cost": 50000
  },
  {
   "raw": "Robot 4",
   "normalised": "robot 4",
   "status": "auto",
   "machine_id": "m-r4",
   "machine": "Robot 4",
   "score": 1.0,
   "candidates": [
    {
     "machine_id": "m-r4",
     "machine": "Robot 4",
     "score": 1.0
    }
   ],
   "rows": 1,
   "impact_hours": 0.0,
   "impact_cost": 0
  },
  {
   "raw": "robot four",
   "normalised": "robot 4",
   "status": "auto",
   "machine_id": "m-r4",
   "machine": "Robot 4",
   "score": 1.0,
   "candidates": [
    {
     "machine_id": "m-r4",
     "machine": "Robot 4",
     "score": 1.0
    }
   ],
   "rows": 1,
   "impact_hours": 1.5,
   "impact_cost": 37500
  }
 ],
 "machines_review": [
  {
   "raw": "Ghost Wrapper",
   "normalised": "ghost wrapper",
   "status": "none",
   "machine_id": null,
   "machine": null,
   "score": 0.15,
   "candidates": [],
   "rows": 2,
   "impact_hours": 0.5,
   "impact_cost": 12500
  },
  {
   "raw": "Conv 2 infeed",
   "normalised": "conveyor 2 infeed",
   "status": "review",
   "machine_id": null,
   "machine": null,
   "score": 0.704,
   "candidates": [
    {
     "machine_id": "m-c2",
     "machine": "Conveyor 2",
     "score": 0.704
    }
   ],
   "rows": 1,
   "impact_hours": 0.0,
   "impact_cost": 0
  }
 ],
 "suggestions": [
  {
   "id": "demo-code-1",
   "pattern": "comms hmi loss",
   "code": "COMMS-LOSS-HMI",
   "label": "comms loss hmi",
   "occurrences": 3,
   "machines": [
    "Filler 1"
   ],
   "evidence": [
    "work_order:r11",
    "work_order:r10",
    "work_order:r9"
   ]
  },
  {
   "id": "demo-code-2",
   "pattern": "break film",
   "code": "FILM-BREAK",
   "label": "film break",
   "occurrences": 2,
   "machines": [
    "Ghost Wrapper"
   ],
   "evidence": [
    "work_order:r22",
    "work_order:r21"
   ]
  }
 ],
 "more_data": [
  {
   "key": "machines",
   "text": "2 machine names from the CMMS need a person to say which machine they are; 3 work orders wait on them."
  },
  {
   "key": "history",
   "text": "The export covers 64 days before 2026-12-08. An export from 2026-09-09 on would complete the 90-day baseline."
  },
  {
   "key": "failure_codes",
   "text": "Confirm 2 suggested failure codes so the same faults group the same way every time."
  },
  {
   "key": "lifecycle",
   "text": "2 installed parts have no lifecycle record yet; they are listed apart, never counted as safe."
  },
  {
   "key": "spares_qty",
   "text": "1 spares row has no quantity and is not counted as spares on the shelf."
  },
  {
   "key": "manuals",
   "text": "OEM manuals would add fault codes and spare-parts lists to the machines."
  },
  {
   "key": "robot_hmi",
   "text": "Robot and HMI backups would add alarm history to the repeat faults."
  }
 ],
 "files": {
  "work_orders": {
   "filename": "cmms_export_ugly.csv",
   "file_type": "csv",
   "sheet": null,
   "header_row": 5,
   "columns": {
    "external_id": "WO #",
    "asset": "Equip.",
    "opened_at": "Date Reported",
    "closed_at": "Completed",
    "description": "Problem / Description",
    "failure_code": "Fault Code",
    "downtime": "Down Time",
    "type": "Type",
    "part": "Part Used"
   },
   "missing_fields": [],
   "rows_read": 14,
   "rows_used": 13,
   "rows_left_out": 1,
   "junk_rows": 7,
   "duplicate_rows": 1,
   "merged_cells": 0,
   "date_order": "month_first",
   "date_rules": {
    "excel_serial": 2,
    "iso": 2,
    "month_first": 17,
    "month_name": 3
   },
   "downtime_unit": "hours",
   "downtime_rules": {
    "column_unit": 3,
    "h_mm": 1,
    "unit_in_cell": 7
   },
   "type_rule_rows": 2
  },
  "spares": {
   "filename": "spares_ugly.csv",
   "file_type": "csv",
   "sheet": null,
   "header_row": 4,
   "columns": {
    "catalog_number": "Mfr Part #",
    "qty": "Qty On Hand",
    "description": "Description",
    "manufacturer": "Manufacturer",
    "bin": "Bin"
   },
   "missing_fields": [],
   "rows_used": 5,
   "rows_left_out": 0,
   "junk_rows": 4,
   "duplicate_rows": 1,
   "merged_cells": 0,
   "unknown_qty": 1,
   "loose_matches": 1
  }
 },
 "issues": [
  {
   "file": "cmms_export_ugly.csv",
   "kind": "work_orders",
   "row": 19,
   "field": "opened_at",
   "problem": "not a date: 'TBD'",
   "kept": false
  },
  {
   "file": "cmms_export_ugly.csv",
   "kind": "work_orders",
   "row": 23,
   "field": "downtime",
   "problem": "not a duration: 'a while'",
   "kept": true
  }
 ],
 "issues_total": 2,
 "missing": [
  "robot_hmi",
  "manuals"
 ],
 "labels": {
  "spares:r5": "spares_ugly.csv row 5 (1756-l61, qty 1)",
  "spares:r6": "spares_ugly.csv row 6 (1756 IB16/A, qty 2)",
  "spares:r7": "spares_ugly.csv row 7 (1756-ENBT/A, qty 0)",
  "work_order:r10": "cmms_export_ugly.csv row 10, WO 10040",
  "work_order:r11": "cmms_export_ugly.csv row 11, WO 10021",
  "work_order:r21": "cmms_export_ugly.csv row 21, WO 10044",
  "work_order:r22": "cmms_export_ugly.csv row 22, WO 10039",
  "work_order:r6": "cmms_export_ugly.csv row 6, WO 10045",
  "work_order:r7": "cmms_export_ugly.csv row 7, WO 10032",
  "work_order:r8": "cmms_export_ugly.csv row 8, WO 10011",
  "work_order:r9": "cmms_export_ugly.csv row 9, WO 10050"
 },
 "method": [
  "Files are read as exported: report titles above the header, merged cells, repeated headers, totals and duplicated rows are skipped and counted; dates are read in the column's own order (day or month first) and Excel serial dates are converted; downtime units are read per cell (2 hrs, 90 min, 1:30) or from the column header.",
  "Machine names are matched with fixed rules (abbreviations, number words, leading zeros). A score of 0.9 or more with one best machine is applied and listed; anything lower goes to one review list, biggest downtime first. Names a person confirmed are reused on every upload.",
  "Failure-code suggestions come from repeat faults grouped by description; they apply only after a person confirms them.",
  "When a spares sheet is uploaded, it is the shelf: a part has a spare only with an exact match (same catalog number and series) and a quantity above zero. Unknown quantities are not counted.",
  "Method version day-one-2026-12. Uploaded files are not kept and nothing is written back to any plant system.",
  "Obsolete parts are installed devices whose latest lifecycle record says Discontinued or End of Life. Each status shows its source. Unknown means not researched yet; it is listed apart and never counted as safe.",
  "No spare means no usable exact spare on the shelf of the plant's storeroom. Without a spares list this is not claimed.",
  "Repeat faults are failure work orders opened in the last 90 days, grouped per machine by their failure code, else a fault code written in the description (SRVO-062, F004), else the plant's confirmed failure-code map, else the description (synonyms folded, similar wording joined); 2 or more is a repeat. Preventive and inspection orders never count as failures.",
  "Hours lost are the downtime minutes recorded on those work orders; orders without downtime count 0 hours. Cost is hours x the line's cost of downtime ($25K an hour; source: Plant finance).",
  "PM gaps are machines with failures in the window and no active PM task. Knowledge gaps are machines with no manual or no confirmed fault codes.",
  "The headline is one of a fixed set of sentences filled with the numbers above. It is never written by an AI. This report never says a part is compatible or safe to install.",
  "Method version line-health-2026-12b. The same inputs always give the same report."
 ],
 "method_version": "day-one-2026-12"
}
;
