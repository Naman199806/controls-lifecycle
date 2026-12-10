/** Synthetic Maximo-style export for "Try the sample export" (offline demo). Same rows as
 *  packages/rules/tests/fixtures/stops_from_wo/maximo_style.csv. */
export const SAMPLE_NAME = "maximo-sample-line-2.csv";
export const SAMPLE_LINE_ASSETS = ["Filler", "Capper", "Labeler", "Case packer"];
export const SAMPLE_CSV = [
  "WONUM,DESCRIPTION,WORKTYPE,WOPRIORITY,ASSETNUM,REPORTDATE,ACTSTART,ACTFINISH,DOWNTIME,FAILURECODE,PMNUM",
  "WO1001,\"Filler down, jammed star wheel\",EM,1,FILLER,2026-11-02 02:14,2026-11-02 02:20,2026-11-02 03:05,,JAM,",
  "WO1002,Monthly lube capper chucks,PM,3,CAPPER,2026-11-02 07:00,2026-11-02 07:10,2026-11-02 08:00,,,PM200",
  "WO1003,\"Labeler faulted, glue pump tripped\",CM,2,LABELER,2026-11-03 10:00,2026-11-03 10:05,2026-11-03 11:30,0.75,GLUE,",
  "WO1004,Replace guard bolt,CM,4,CASEPACKER,2026-11-04 09:00,2026-11-04 09:30,2026-11-04 09:45,,,",
  "WO1005,Boiler burner tripped,EM,1,BOILER,2026-11-04 11:00,2026-11-04 11:05,2026-11-04 12:00,,TRIP,",
  "WO1006,\"Filler stopped again, star wheel\",CM,1,FILLER,2026-11-02 02:30,,2026-11-02 03:40,,JAM,",
  "WO1007,Capper not running,CM,2,CAPPER,2026-11-05 08:00,,,,,",
].join("\n") + "\n";
