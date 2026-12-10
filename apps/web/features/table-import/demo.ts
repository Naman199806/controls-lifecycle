/** Sample-mode preview (brief 145): the real output of api.routes.table_import.build_preview for the synthetic SQL
 *  Server export tests/fixtures/tables/sqlserver_stops.csv on a synthetic Line 3, with a scripted AI proposal for the
 *  two columns the rules left unplaced. Generated once; nothing here is customer data. */
import type { TableImportPreview, TableImportResult } from "./types";

export const DEMO_PREVIEW: TableImportPreview = {
 "line_id": "00000000-0000-4000-8000-0000000000e3",
 "line": "Line 3",
 "source_name": "Dashboard stops query",
 "file": {
  "filename": "sqlserver_stops.csv",
  "file_type": "csv",
  "layout": "comma",
  "sheet": null,
  "sheets": [
   {
    "name": null,
    "data_rows": 6,
    "header_rows": [
     1
    ],
    "merged_header": false
   }
  ],
  "unreadable_sheets": []
 },
 "target": "stops",
 "target_reason": "the headers carry start, end, duration or reason: a stop log",
 "targets": [
  {
   "name": "stops",
   "label": "Stops / downtime events"
  },
  {
   "name": "work_orders",
   "label": "Work orders"
  },
  {
   "name": "production",
   "label": "Production counts"
  }
 ],
 "fields": [
  {
   "name": "start",
   "label": "Start",
   "help": "when the stop (or interval) began",
   "required": true
  },
  {
   "name": "end",
   "label": "End",
   "help": "when it ended / the machine ran again",
   "required": true
  },
  {
   "name": "duration",
   "label": "Duration",
   "help": "how long it lasted (1:30, 90 min, 1.5 h)",
   "required": true
  },
  {
   "name": "date",
   "label": "Date",
   "help": "the day, when start and end are times only",
   "required": false
  },
  {
   "name": "machine",
   "label": "Machine",
   "help": "which machine",
   "required": false
  },
  {
   "name": "line",
   "label": "Line",
   "help": "which line (rows of other lines are skipped)",
   "required": false
  },
  {
   "name": "fault_code",
   "label": "Fault code",
   "help": "the fault, alarm or stop code",
   "required": false
  },
  {
   "name": "reason",
   "label": "Reason",
   "help": "the reason or description in words",
   "required": false
  },
  {
   "name": "action",
   "label": "Action taken",
   "help": "what was done to fix it",
   "required": false
  },
  {
   "name": "shift",
   "label": "Shift",
   "help": "shift or crew",
   "required": false
  },
  {
   "name": "planned",
   "label": "Planned / unplanned",
   "help": "planned or unplanned stop",
   "required": false
  }
 ],
 "columns": [
  {
   "index": 0,
   "header": "StopID",
   "field": "notes",
   "origin": "ai",
   "reason": "AI: a row number from the database, not a field",
   "samples": [
    "1001",
    "1002",
    "1003",
    "1004",
    "1005"
   ],
   "warnings": []
  },
  {
   "index": 1,
   "header": "EquipmentName",
   "field": "machine",
   "origin": "header",
   "reason": "header 'EquipmentName' means machine",
   "samples": [
    "FILLER_01",
    "CAPPER_02",
    "LABELER_03",
    "CASEPACKER_04"
   ],
   "warnings": []
  },
  {
   "index": 2,
   "header": "StartTime",
   "field": "start",
   "origin": "header",
   "reason": "header 'StartTime' means start",
   "samples": [
    "2026-11-02 06:10:00.000",
    "2026-11-02 09:05:00.000",
    "2026-11-03 14:00:00.000",
    "2026-11-04 23:40:00.000",
    "2026-11-05 07:15:00.000"
   ],
   "warnings": []
  },
  {
   "index": 3,
   "header": "EndTime",
   "field": "end",
   "origin": "header",
   "reason": "header 'EndTime' means end",
   "samples": [
    "2026-11-02 06:40:00.000",
    "2026-11-02 10:35:00.000",
    "2026-11-03 15:30:00.000",
    "2026-11-05 00:25:00.000",
    "2026-11-06 11:20:00.000"
   ],
   "warnings": []
  },
  {
   "index": 4,
   "header": "DurationSec",
   "field": "duration",
   "origin": "header",
   "reason": "header 'DurationSec' means duration",
   "samples": [
    "1800",
    "5400",
    "2700",
    "1200"
   ],
   "warnings": []
  },
  {
   "index": 5,
   "header": "StopCode",
   "field": "fault_code",
   "origin": "header",
   "reason": "header 'StopCode' means fault code",
   "samples": [
    "E102",
    "J17",
    "W03",
    "G08"
   ],
   "warnings": []
  },
  {
   "index": 6,
   "header": "StopReason",
   "field": "reason",
   "origin": "header",
   "reason": "header 'StopReason' means reason",
   "samples": [
    "Bowl low level",
    "Cap chute jam",
    "Label web break",
    "Glue gun fault"
   ],
   "warnings": []
  },
  {
   "index": 7,
   "header": "ShiftCode",
   "field": "shift",
   "origin": "header",
   "reason": "header 'ShiftCode' means shift",
   "samples": [
    "A",
    "B",
    "C"
   ],
   "warnings": []
  },
  {
   "index": 8,
   "header": "EnteredBy",
   "field": "notes",
   "origin": "ai",
   "reason": "AI: who typed the row; kept with the stop",
   "samples": [
    "dash"
   ],
   "warnings": []
  }
 ],
 "saved": {
  "status": "none",
  "id": null,
  "source_name": null,
  "confirmed_at": null,
  "added_headers": [],
  "removed_headers": []
 },
 "locale": "en-US",
 "date_order": "month_first",
 "date_order_reason": "the values fit either order; the plant's locale (en-US) writes month first",
 "duration_units": {
  "DurationSec": "seconds (named in the header)"
 },
 "missing": [],
 "needs": [],
 "ready": true,
 "no_questions": false,
 "preview_rows": [
  {
   "source_row": 2,
   "started_at": "2026-11-02T06:10:00Z",
   "ended_at": "2026-11-02T06:40:00Z",
   "minutes": 30,
   "end_rule": "end",
   "machine_raw": "FILLER_01",
   "machine": "Filler 1",
   "machine_status": "auto",
   "fault_code": "E102",
   "reason_text": "Bowl low level · Shift: A · StopID: 1001; EnteredBy: dash",
   "planned": false
  },
  {
   "source_row": 3,
   "started_at": "2026-11-02T09:05:00Z",
   "ended_at": "2026-11-02T10:35:00Z",
   "minutes": 90,
   "end_rule": "end",
   "machine_raw": "CAPPER_02",
   "machine": "Capper 2",
   "machine_status": "auto",
   "fault_code": "J17",
   "reason_text": "Cap chute jam · Shift: A · StopID: 1002; EnteredBy: dash",
   "planned": false
  },
  {
   "source_row": 4,
   "started_at": "2026-11-03T14:00:00Z",
   "ended_at": "2026-11-03T15:30:00Z",
   "minutes": 90,
   "end_rule": "end",
   "machine_raw": "LABELER_03",
   "machine": "Labeler 3",
   "machine_status": "auto",
   "fault_code": "W03",
   "reason_text": "Label web break · Shift: B · StopID: 1003; EnteredBy: dash",
   "planned": false
  },
  {
   "source_row": 5,
   "started_at": "2026-11-04T23:40:00Z",
   "ended_at": "2026-11-05T00:25:00Z",
   "minutes": 45,
   "end_rule": "end",
   "machine_raw": "CASEPACKER_04",
   "machine": null,
   "machine_status": "review",
   "fault_code": "G08",
   "reason_text": "Glue gun fault · Shift: C · StopID: 1004; EnteredBy: dash",
   "planned": false
  },
  {
   "source_row": 7,
   "started_at": "2026-11-06T11:00:00Z",
   "ended_at": "2026-11-06T11:20:00Z",
   "minutes": 20,
   "end_rule": "end",
   "machine_raw": "CAPPER_02",
   "machine": "Capper 2",
   "machine_status": "auto",
   "fault_code": "J17",
   "reason_text": "Cap chute jam · Shift: B · StopID: 1006; EnteredBy: dash",
   "planned": false
  }
 ],
 "summary": {
  "data_rows": 6,
  "imported": 5,
  "skipped": 2,
  "reasons": [
   {
    "code": "duplicate",
    "stage": "file",
    "reason": "the same values as an earlier row",
    "count": 1,
    "rows": [
     8
    ]
   },
   {
    "code": "no_end",
    "stage": "rules",
    "reason": "no end time and no duration (an open stop): not counted",
    "count": 1,
    "rows": [
     6
    ]
   }
  ],
  "notes_columns": [
   "StopID",
   "EnteredBy"
  ],
  "skipped_columns": []
 },
 "machines": [
  {
   "raw": "CASEPACKER_04",
   "machine": null,
   "status": "review",
   "score": 0.605,
   "rows": 1
  },
  {
   "raw": "CAPPER_02",
   "machine": "Capper 2",
   "status": "auto",
   "score": 1.0,
   "rows": 2
  },
  {
   "raw": "FILLER_01",
   "machine": "Filler 1",
   "status": "auto",
   "score": 1.0,
   "rows": 1
  },
  {
   "raw": "LABELER_03",
   "machine": "Labeler 3",
   "status": "auto",
   "score": 1.0,
   "rows": 1
  }
 ],
 "ai": {
  "status": "ok",
  "label": "AI proposal · needs review: confirm each column in the preview",
  "message": null,
  "dropped": []
 },
 "method": "table-mapping-2026-12"
};

export const DEMO_RESULT: TableImportResult = {
 line_id: DEMO_PREVIEW.line_id,
 source_name: DEMO_PREVIEW.source_name,
 target: "stops",
 import_id: "00000000-0000-4000-8000-0000000000f1",
 imported: 5,
 matched_machines: 4,
 incidents_created: 0,
 machines_to_review: DEMO_PREVIEW.machines.filter((m) => m.status === "review" || m.status === "none"),
 summary: DEMO_PREVIEW.summary,
 mapping_id: "00000000-0000-4000-8000-0000000000f2",
 saved: "new",
 used_saved_mapping: false,
};
