/** Synthetic Maximo-style export for the "Try sample export" button (mock mode only). */
export const SAMPLE_NAME = "maximo-sample.csv";
export const SAMPLE_CSV = [
  "WONUM,DESCRIPTION,ASSETNUM,LOCATION,WORKTYPE,STATUS,REPORTDATE,ACTFINISH,FAILURECODE,ITEMNUM,DOWNTIME",
  "WO-1001,Replaced failed Ethernet module after comms loss,PRESS-LINE-01,BLDG2,CM,CLOSE,2026-03-04 08:15,2026-03-04 11:15,COMMLOSS,1756-ENBT/A,3",
  "WO-1002,Quarterly PM on press hydraulics,PRESS-LINE-01,BLDG2,PM,CLOSE,2026-04-01 07:00,2026-04-01 09:00,,,0",
  "WO-1003,Drive fault F0004 reset and fan replaced,PACKER 3,BLDG3,EM,COMP,3/18/2026 2:40 PM,3/18/2026 6:10 PM,OVERTEMP,25B-D010N104,3.5",
  "WO-1004,Missing open date,PACKER 3,BLDG3,CM,CLOSE,,2026-05-02 10:00,,1756-IB16,1",
  "WO-1005,Power supply swapped,Filler_Line3,BLDG1,CM,CLOSE,2026-06-10 10:00,2026-06-10 12:00,PWR,1756-PA72,2",
  "WO-1006,Input card replaced,Unknown asset,BLDG9,CM,CLOSE,2026-07-01T06:00:00Z,2026-07-01T07:30:00Z,IOFAIL,1756-IB16/B,1.5",
].join("\n") + "\n";
