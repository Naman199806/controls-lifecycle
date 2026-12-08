/** Synthetic Maximo ASSET export for the "Try sample register" button (mock mode only). */
export const SAMPLE_NAME = "maximo-assets-sample.csv";
export const SAMPLE_CSV = [
  "ASSETNUM,DESCRIPTION,MANUFACTURER,MODELNUM,SERIALNUM,LOCATION,PARENT,PRIORITY,INSTALLDATE,ASSETTYPE",
  "CMP-001,Air compressor 1,Atlas Copco,GA37,API123456,UTIL-AIR,,4,2015-03-01,Compressor",
  "CMP-002,ATLAS GA37 COMP #2,,,API123457,UTIL-AIR,,3,2016-05-12,",
  "RB-10,Weld robot cell 10,FANUC,R-2000iC/165F,F12345,BODY-L1,,5,2019,Robot",
  "RB-10-CTRL,Robot controller,FANUC,R-30iB Plus,F12346,,RB-10,5,2019,",
  "PR-4,Servo press 4,Schuler,MSD 400,SCH-4410,BODY-L1,,5,2018,Press",
  "GA-7,Bore gauge set,Mitutoyo,511-711,MT-0099,QC-LAB,,2,2021-01-15,",
  "VS-2,KEYENCE IV3 SENSOR STN4,,,,QC-LAB,,3,2022,",
  "CHL-1,Process chiller,Trane,CGAM 052,TR-77,UTIL-AIR,,4,2011,Chiller",
  ",Orphan row with no id,Keyence,IV3-500CA,K1,QC-LAB,,2,2021,",
  "PMP-3,Coolant pump,Grundfos,CR 10-4,G-778,BODY-L1,,9,2012,Pump",
].join("\n") + "\n";
