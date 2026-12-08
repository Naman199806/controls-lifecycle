/** Demo line KPIs for offline (mock) mode. GENERATED from rules.kpi with synthetic shifts and stops for
 *  "Filler line 1" (14 days, 3 shifts a day); regenerate with demo-data.gen.py rather than edit by hand. Sample data, not plant records. */
import type { KpiSummary, LineKpis } from "./types";

export const DEMO_LINE_ID = "line-a1";

export const DEMO_LINE_KPIS: LineKpis = {
 "line": {
  "id": "line-a1",
  "name": "Filler line 1"
 },
 "window": {
  "start": "2026-11-30T00:00:00Z",
  "end": "2026-12-07T00:00:00Z",
  "days": 7.0
 },
 "previous_window": {
  "start": "2026-11-23T00:00:00Z",
  "end": "2026-11-30T00:00:00Z",
  "days": 7.0
 },
 "current": {
  "key": "current",
  "label": "This period",
  "availability": 0.9657548125633232,
  "performance": 0.862704574066303,
  "quality": 0.9809930319944548,
  "oee": 0.8173252279635258,
  "inputs": {
   "period_minutes": 10080.0,
   "planned_downtime_minutes": 210.0,
   "planned_production_minutes": 9870.0,
   "unplanned_downtime_minutes": 338.0,
   "run_minutes": 9532.0,
   "total_count": 164466,
   "good_count": 161340,
   "scrap_count": 3126,
   "ideal_output_minutes": 8223.3,
   "periods": 21
  },
  "formula": {
   "availability": "Availability = run time / planned production time = 9532 / 9870 min = 96.6%",
   "performance": "Performance = ideal cycle time x total count / run time = 8223.3 / 9532 min = 86.3%",
   "quality": "Quality = good / total = 161340 / 164466 = 98.1%",
   "oee": "OEE = availability x performance x quality = 96.6% x 86.3% x 98.1% = 81.7%",
   "planned_production_time": "Planned production time = period time - planned downtime = 10080 - 210 min = 9870 min"
  },
  "warnings": [],
  "source": "ISO 22400-2:2014 KPIs for manufacturing operations management (availability, effectiveness, quality ratio, OEE index) and Nakajima, Introduction to TPM (1988). Planned downtime is excluded from availability."
 },
 "previous": {
  "key": "previous",
  "label": "Previous period",
  "availability": 0.9584599797365755,
  "performance": 0.8439006342494715,
  "quality": 0.9800458457029048,
  "oee": 0.7927051671732522,
  "inputs": {
   "period_minutes": 10080.0,
   "planned_downtime_minutes": 210.0,
   "planned_production_minutes": 9870.0,
   "unplanned_downtime_minutes": 410.0,
   "run_minutes": 9460.0,
   "total_count": 159666,
   "good_count": 156480,
   "scrap_count": 3186,
   "ideal_output_minutes": 7983.3,
   "periods": 21
  },
  "formula": {
   "availability": "Availability = run time / planned production time = 9460 / 9870 min = 95.8%",
   "performance": "Performance = ideal cycle time x total count / run time = 7983.3 / 9460 min = 84.4%",
   "quality": "Quality = good / total = 156480 / 159666 = 98.0%",
   "oee": "OEE = availability x performance x quality = 95.8% x 84.4% x 98.0% = 79.3%",
   "planned_production_time": "Planned production time = period time - planned downtime = 10080 - 210 min = 9870 min"
  },
  "warnings": [],
  "source": "ISO 22400-2:2014 KPIs for manufacturing operations management (availability, effectiveness, quality ratio, OEE index) and Nakajima, Introduction to TPM (1988). Planned downtime is excluded from availability."
 },
 "change": {
  "oee_points": 2.462006079027357,
  "availability_points": 0.7294832826747699,
  "performance_points": 1.8803939816831483,
  "quality_points": 0.09471862915499951,
  "direction": "up"
 },
 "trend": [
  {
   "key": "2026-11-30",
   "label": "2026-11-30",
   "availability": 0.9723404255319149,
   "performance": 0.8579868708971553,
   "quality": 0.9818923743942872,
   "oee": 0.8191489361702128,
   "inputs": {
    "period_minutes": 1440.0,
    "planned_downtime_minutes": 30.0,
    "planned_production_minutes": 1410.0,
    "unplanned_downtime_minutes": 39.0,
    "run_minutes": 1371.0,
    "total_count": 23526,
    "good_count": 23100,
    "scrap_count": 426,
    "ideal_output_minutes": 1176.3,
    "periods": 3
   },
   "formula": {
    "availability": "Availability = run time / planned production time = 1371 / 1410 min = 97.2%",
    "performance": "Performance = ideal cycle time x total count / run time = 1176.3 / 1371 min = 85.8%",
    "quality": "Quality = good / total = 23100 / 23526 = 98.2%",
    "oee": "OEE = availability x performance x quality = 97.2% x 85.8% x 98.2% = 81.9%",
    "planned_production_time": "Planned production time = period time - planned downtime = 1440 - 30 min = 1410 min"
   },
   "warnings": [],
   "source": "ISO 22400-2:2014 KPIs for manufacturing operations management (availability, effectiveness, quality ratio, OEE index) and Nakajima, Introduction to TPM (1988). Planned downtime is excluded from availability."
  },
  {
   "key": "2026-12-01",
   "label": "2026-12-01",
   "availability": 0.9716312056737588,
   "performance": 0.8450364963503649,
   "quality": 0.9821197201347499,
   "oee": 0.8063829787234043,
   "inputs": {
    "period_minutes": 1440.0,
    "planned_downtime_minutes": 30.0,
    "planned_production_minutes": 1410.0,
    "unplanned_downtime_minutes": 40.0,
    "run_minutes": 1370.0,
    "total_count": 23154,
    "good_count": 22740,
    "scrap_count": 414,
    "ideal_output_minutes": 1157.7,
    "periods": 3
   },
   "formula": {
    "availability": "Availability = run time / planned production time = 1370 / 1410 min = 97.2%",
    "performance": "Performance = ideal cycle time x total count / run time = 1157.7 / 1370 min = 84.5%",
    "quality": "Quality = good / total = 22740 / 23154 = 98.2%",
    "oee": "OEE = availability x performance x quality = 97.2% x 84.5% x 98.2% = 80.6%",
    "planned_production_time": "Planned production time = period time - planned downtime = 1440 - 30 min = 1410 min"
   },
   "warnings": [],
   "source": "ISO 22400-2:2014 KPIs for manufacturing operations management (availability, effectiveness, quality ratio, OEE index) and Nakajima, Introduction to TPM (1988). Planned downtime is excluded from availability."
  },
  {
   "key": "2026-12-02",
   "label": "2026-12-02",
   "availability": 0.9531914893617022,
   "performance": 0.8475446428571428,
   "quality": 0.9823544903871477,
   "oee": 0.7936170212765957,
   "inputs": {
    "period_minutes": 1440.0,
    "planned_downtime_minutes": 30.0,
    "planned_production_minutes": 1410.0,
    "unplanned_downtime_minutes": 66.0,
    "run_minutes": 1344.0,
    "total_count": 22782,
    "good_count": 22380,
    "scrap_count": 402,
    "ideal_output_minutes": 1139.1,
    "periods": 3
   },
   "formula": {
    "availability": "Availability = run time / planned production time = 1344 / 1410 min = 95.3%",
    "performance": "Performance = ideal cycle time x total count / run time = 1139.1 / 1344 min = 84.8%",
    "quality": "Quality = good / total = 22380 / 22782 = 98.2%",
    "oee": "OEE = availability x performance x quality = 95.3% x 84.8% x 98.2% = 79.4%",
    "planned_production_time": "Planned production time = period time - planned downtime = 1440 - 30 min = 1410 min"
   },
   "warnings": [],
   "source": "ISO 22400-2:2014 KPIs for manufacturing operations management (availability, effectiveness, quality ratio, OEE index) and Nakajima, Introduction to TPM (1988). Planned downtime is excluded from availability."
  },
  {
   "key": "2026-12-03",
   "label": "2026-12-03",
   "availability": 0.9659574468085106,
   "performance": 0.8936123348017622,
   "quality": 0.9785555829430613,
   "oee": 0.8446808510638297,
   "inputs": {
    "period_minutes": 1440.0,
    "planned_downtime_minutes": 30.0,
    "planned_production_minutes": 1410.0,
    "unplanned_downtime_minutes": 48.0,
    "run_minutes": 1362.0,
    "total_count": 24342,
    "good_count": 23820,
    "scrap_count": 522,
    "ideal_output_minutes": 1217.1,
    "periods": 3
   },
   "formula": {
    "availability": "Availability = run time / planned production time = 1362 / 1410 min = 96.6%",
    "performance": "Performance = ideal cycle time x total count / run time = 1217.1 / 1362 min = 89.4%",
    "quality": "Quality = good / total = 23820 / 24342 = 97.9%",
    "oee": "OEE = availability x performance x quality = 96.6% x 89.4% x 97.9% = 84.5%",
    "planned_production_time": "Planned production time = period time - planned downtime = 1440 - 30 min = 1410 min"
   },
   "warnings": [],
   "source": "ISO 22400-2:2014 KPIs for manufacturing operations management (availability, effectiveness, quality ratio, OEE index) and Nakajima, Introduction to TPM (1988). Planned downtime is excluded from availability."
  },
  {
   "key": "2026-12-04",
   "label": "2026-12-04",
   "availability": 0.9723404255319149,
   "performance": 0.8693654266958425,
   "quality": 0.9841429650138435,
   "oee": 0.8319148936170213,
   "inputs": {
    "period_minutes": 1440.0,
    "planned_downtime_minutes": 30.0,
    "planned_production_minutes": 1410.0,
    "unplanned_downtime_minutes": 39.0,
    "run_minutes": 1371.0,
    "total_count": 23838,
    "good_count": 23460,
    "scrap_count": 378,
    "ideal_output_minutes": 1191.9,
    "periods": 3
   },
   "formula": {
    "availability": "Availability = run time / planned production time = 1371 / 1410 min = 97.2%",
    "performance": "Performance = ideal cycle time x total count / run time = 1191.9 / 1371 min = 86.9%",
    "quality": "Quality = good / total = 23460 / 23838 = 98.4%",
    "oee": "OEE = availability x performance x quality = 97.2% x 86.9% x 98.4% = 83.2%",
    "planned_production_time": "Planned production time = period time - planned downtime = 1440 - 30 min = 1410 min"
   },
   "warnings": [],
   "source": "ISO 22400-2:2014 KPIs for manufacturing operations management (availability, effectiveness, quality ratio, OEE index) and Nakajima, Introduction to TPM (1988). Planned downtime is excluded from availability."
  },
  {
   "key": "2026-12-05",
   "label": "2026-12-05",
   "availability": 0.9595744680851064,
   "performance": 0.8720620842572062,
   "quality": 0.9788965166539537,
   "oee": 0.8191489361702128,
   "inputs": {
    "period_minutes": 1440.0,
    "planned_downtime_minutes": 30.0,
    "planned_production_minutes": 1410.0,
    "unplanned_downtime_minutes": 57.0,
    "run_minutes": 1353.0,
    "total_count": 23598,
    "good_count": 23100,
    "scrap_count": 498,
    "ideal_output_minutes": 1179.9,
    "periods": 3
   },
   "formula": {
    "availability": "Availability = run time / planned production time = 1353 / 1410 min = 96.0%",
    "performance": "Performance = ideal cycle time x total count / run time = 1179.9 / 1353 min = 87.2%",
    "quality": "Quality = good / total = 23100 / 23598 = 97.9%",
    "oee": "OEE = availability x performance x quality = 96.0% x 87.2% x 97.9% = 81.9%",
    "planned_production_time": "Planned production time = period time - planned downtime = 1440 - 30 min = 1410 min"
   },
   "warnings": [],
   "source": "ISO 22400-2:2014 KPIs for manufacturing operations management (availability, effectiveness, quality ratio, OEE index) and Nakajima, Introduction to TPM (1988). Planned downtime is excluded from availability."
  },
  {
   "key": "2026-12-06",
   "label": "2026-12-06",
   "availability": 0.9652482269503546,
   "performance": 0.853269654665687,
   "quality": 0.9790751743735469,
   "oee": 0.8063829787234043,
   "inputs": {
    "period_minutes": 1440.0,
    "planned_downtime_minutes": 30.0,
    "planned_production_minutes": 1410.0,
    "unplanned_downtime_minutes": 49.0,
    "run_minutes": 1361.0,
    "total_count": 23226,
    "good_count": 22740,
    "scrap_count": 486,
    "ideal_output_minutes": 1161.3,
    "periods": 3
   },
   "formula": {
    "availability": "Availability = run time / planned production time = 1361 / 1410 min = 96.5%",
    "performance": "Performance = ideal cycle time x total count / run time = 1161.3 / 1361 min = 85.3%",
    "quality": "Quality = good / total = 22740 / 23226 = 97.9%",
    "oee": "OEE = availability x performance x quality = 96.5% x 85.3% x 97.9% = 80.6%",
    "planned_production_time": "Planned production time = period time - planned downtime = 1440 - 30 min = 1410 min"
   },
   "warnings": [],
   "source": "ISO 22400-2:2014 KPIs for manufacturing operations management (availability, effectiveness, quality ratio, OEE index) and Nakajima, Introduction to TPM (1988). Planned downtime is excluded from availability."
  }
 ],
 "by_shift": [
  {
   "key": "A",
   "label": "Shift A",
   "availability": 0.9371428571428572,
   "performance": 0.9580962059620596,
   "quality": 0.9829226036841919,
   "oee": 0.8825396825396825,
   "inputs": {
    "period_minutes": 3360.0,
    "planned_downtime_minutes": 210.0,
    "planned_production_minutes": 3150.0,
    "unplanned_downtime_minutes": 198.0,
    "run_minutes": 2952.0,
    "total_count": 56566,
    "good_count": 55600,
    "scrap_count": 966,
    "ideal_output_minutes": 2828.3,
    "periods": 7
   },
   "formula": {
    "availability": "Availability = run time / planned production time = 2952 / 3150 min = 93.7%",
    "performance": "Performance = ideal cycle time x total count / run time = 2828.3 / 2952 min = 95.8%",
    "quality": "Quality = good / total = 55600 / 56566 = 98.3%",
    "oee": "OEE = availability x performance x quality = 93.7% x 95.8% x 98.3% = 88.3%",
    "planned_production_time": "Planned production time = period time - planned downtime = 3360 - 210 min = 3150 min"
   },
   "warnings": [],
   "source": "ISO 22400-2:2014 KPIs for manufacturing operations management (availability, effectiveness, quality ratio, OEE index) and Nakajima, Introduction to TPM (1988). Planned downtime is excluded from availability."
  },
  {
   "key": "B",
   "label": "Shift B",
   "availability": 0.9744047619047619,
   "performance": 0.8379047037263286,
   "quality": 0.9802063208544454,
   "oee": 0.800297619047619,
   "inputs": {
    "period_minutes": 3360.0,
    "planned_downtime_minutes": 0.0,
    "planned_production_minutes": 3360.0,
    "unplanned_downtime_minutes": 86.0,
    "run_minutes": 3274.0,
    "total_count": 54866,
    "good_count": 53780,
    "scrap_count": 1086,
    "ideal_output_minutes": 2743.3,
    "periods": 7
   },
   "formula": {
    "availability": "Availability = run time / planned production time = 3274 / 3360 min = 97.4%",
    "performance": "Performance = ideal cycle time x total count / run time = 2743.3 / 3274 min = 83.8%",
    "quality": "Quality = good / total = 53780 / 54866 = 98.0%",
    "oee": "OEE = availability x performance x quality = 97.4% x 83.8% x 98.0% = 80.0%",
    "planned_production_time": "Planned production time = period time - planned downtime = 3360 - 0 min = 3360 min"
   },
   "warnings": [],
   "source": "ISO 22400-2:2014 KPIs for manufacturing operations management (availability, effectiveness, quality ratio, OEE index) and Nakajima, Introduction to TPM (1988). Planned downtime is excluded from availability."
  },
  {
   "key": "C",
   "label": "Shift C",
   "availability": 0.9839285714285714,
   "performance": 0.8020871143375681,
   "quality": 0.9797488403665573,
   "oee": 0.7732142857142857,
   "inputs": {
    "period_minutes": 3360.0,
    "planned_downtime_minutes": 0.0,
    "planned_production_minutes": 3360.0,
    "unplanned_downtime_minutes": 54.0,
    "run_minutes": 3306.0,
    "total_count": 53034,
    "good_count": 51960,
    "scrap_count": 1074,
    "ideal_output_minutes": 2651.7,
    "periods": 7
   },
   "formula": {
    "availability": "Availability = run time / planned production time = 3306 / 3360 min = 98.4%",
    "performance": "Performance = ideal cycle time x total count / run time = 2651.7 / 3306 min = 80.2%",
    "quality": "Quality = good / total = 51960 / 53034 = 98.0%",
    "oee": "OEE = availability x performance x quality = 98.4% x 80.2% x 98.0% = 77.3%",
    "planned_production_time": "Planned production time = period time - planned downtime = 3360 - 0 min = 3360 min"
   },
   "warnings": [],
   "source": "ISO 22400-2:2014 KPIs for manufacturing operations management (availability, effectiveness, quality ratio, OEE index) and Nakajima, Introduction to TPM (1988). Planned downtime is excluded from availability."
  }
 ],
 "by_machine": [],
 "pareto_reason": [
  {
   "key": "JAM",
   "label": "JAM \u00b7 Bottle jam at infeed",
   "machine_id": null,
   "machine_name": null,
   "machine_href": null,
   "risk_score": null,
   "reason_code": "JAM",
   "reason_text": "Bottle jam at infeed",
   "minutes": 198.0,
   "events": 14,
   "share": 0.5857988165680473,
   "cumulative_share": 0.5857988165680473
  },
  {
   "key": "TRQ",
   "label": "TRQ \u00b7 Cap torque fault",
   "machine_id": null,
   "machine_name": null,
   "machine_href": null,
   "risk_score": null,
   "reason_code": "TRQ",
   "reason_text": "Cap torque fault",
   "minutes": 54.0,
   "events": 3,
   "share": 0.15976331360946747,
   "cumulative_share": 0.7455621301775148
  },
  {
   "key": "MAT",
   "label": "MAT \u00b7 Waiting for preforms",
   "machine_id": null,
   "machine_name": null,
   "machine_href": null,
   "risk_score": null,
   "reason_code": "MAT",
   "reason_text": "Waiting for preforms",
   "minutes": 44.0,
   "events": 2,
   "share": 0.1301775147928994,
   "cumulative_share": 0.8757396449704142
  },
  {
   "key": "GRP",
   "label": "GRP \u00b7 Gripper vacuum lost",
   "machine_id": null,
   "machine_name": null,
   "machine_href": null,
   "risk_score": null,
   "reason_code": "GRP",
   "reason_text": "Gripper vacuum lost",
   "minutes": 42.0,
   "events": 2,
   "share": 0.1242603550295858,
   "cumulative_share": 1.0
  }
 ],
 "pareto_machine": [
  {
   "key": "mach-filler",
   "label": "Filler PLC cell",
   "machine_id": "mach-filler",
   "machine_name": "Filler PLC cell",
   "machine_href": "/machines/mach-filler",
   "risk_score": 78,
   "reason_code": null,
   "reason_text": null,
   "minutes": 188.0,
   "events": 9,
   "share": 0.5562130177514792,
   "cumulative_share": 0.5562130177514792
  },
  {
   "key": "mach-press",
   "label": "Cap press",
   "machine_id": "mach-press",
   "machine_name": "Cap press",
   "machine_href": "/machines/mach-press",
   "risk_score": 41,
   "reason_code": null,
   "reason_text": null,
   "minutes": 108.0,
   "events": 10,
   "share": 0.31952662721893493,
   "cumulative_share": 0.8757396449704142
  },
  {
   "key": "mach-robot",
   "label": "Palletizing robot",
   "machine_id": "mach-robot",
   "machine_name": "Palletizing robot",
   "machine_href": "/machines/mach-robot",
   "risk_score": 63,
   "reason_code": null,
   "reason_text": null,
   "minutes": 42.0,
   "events": 2,
   "share": 0.1242603550295858,
   "cumulative_share": 1.0
  }
 ],
 "top_losses": [
  {
   "key": "mach-filler|JAM",
   "label": "Filler PLC cell \u00b7 JAM \u00b7 Bottle jam at infeed",
   "machine_id": "mach-filler",
   "machine_name": "Filler PLC cell",
   "machine_href": "/machines/mach-filler",
   "risk_score": 78,
   "reason_code": "JAM",
   "reason_text": "Bottle jam at infeed",
   "minutes": 144.0,
   "events": 7,
   "share": 0.4260355029585799,
   "cumulative_share": 0.4260355029585799
  },
  {
   "key": "mach-press|JAM",
   "label": "Cap press \u00b7 JAM \u00b7 Cap feeder jam",
   "machine_id": "mach-press",
   "machine_name": "Cap press",
   "machine_href": "/machines/mach-press",
   "risk_score": 41,
   "reason_code": "JAM",
   "reason_text": "Cap feeder jam",
   "minutes": 54.0,
   "events": 7,
   "share": 0.15976331360946747,
   "cumulative_share": 0.5857988165680473
  },
  {
   "key": "mach-press|TRQ",
   "label": "Cap press \u00b7 TRQ \u00b7 Cap torque fault",
   "machine_id": "mach-press",
   "machine_name": "Cap press",
   "machine_href": "/machines/mach-press",
   "risk_score": 41,
   "reason_code": "TRQ",
   "reason_text": "Cap torque fault",
   "minutes": 54.0,
   "events": 3,
   "share": 0.15976331360946747,
   "cumulative_share": 0.7455621301775148
  },
  {
   "key": "mach-filler|MAT",
   "label": "Filler PLC cell \u00b7 MAT \u00b7 Waiting for preforms",
   "machine_id": "mach-filler",
   "machine_name": "Filler PLC cell",
   "machine_href": "/machines/mach-filler",
   "risk_score": 78,
   "reason_code": "MAT",
   "reason_text": "Waiting for preforms",
   "minutes": 44.0,
   "events": 2,
   "share": 0.1301775147928994,
   "cumulative_share": 0.8757396449704142
  },
  {
   "key": "mach-robot|GRP",
   "label": "Palletizing robot \u00b7 GRP \u00b7 Gripper vacuum lost",
   "machine_id": "mach-robot",
   "machine_name": "Palletizing robot",
   "machine_href": "/machines/mach-robot",
   "risk_score": 63,
   "reason_code": "GRP",
   "reason_text": "Gripper vacuum lost",
   "minutes": 42.0,
   "events": 2,
   "share": 0.1242603550295858,
   "cumulative_share": 1.0
  }
 ],
 "reliability": [
  {
   "machine_id": "mach-filler",
   "failures": 9,
   "downtime_minutes": 188.0,
   "planned_minutes": 210.0,
   "basis_minutes": 10080.0,
   "mtbf_minutes": 1075.778,
   "mttr_minutes": 20.889,
   "formula": {
    "mtbf": "MTBF = (scheduled - planned stops - unplanned stops) / failures = (10080.0 - 210 - 188) / 9 min = 1075.778 min",
    "mttr": "MTTR = unplanned stop time / failures = 188 / 9 min = 20.889 min"
   },
   "machine_name": "Filler PLC cell"
  },
  {
   "machine_id": "mach-press",
   "failures": 10,
   "downtime_minutes": 108.0,
   "planned_minutes": 0.0,
   "basis_minutes": 10080.0,
   "mtbf_minutes": 997.2,
   "mttr_minutes": 10.8,
   "formula": {
    "mtbf": "MTBF = (scheduled - planned stops - unplanned stops) / failures = (10080.0 - 0 - 108) / 10 min = 997.2 min",
    "mttr": "MTTR = unplanned stop time / failures = 108 / 10 min = 10.8 min"
   },
   "machine_name": "Cap press"
  },
  {
   "machine_id": "mach-robot",
   "failures": 2,
   "downtime_minutes": 42.0,
   "planned_minutes": 0.0,
   "basis_minutes": 10080.0,
   "mtbf_minutes": 5019.0,
   "mttr_minutes": 21.0,
   "formula": {
    "mtbf": "MTBF = (scheduled - planned stops - unplanned stops) / failures = (10080.0 - 0 - 42) / 2 min = 5019 min",
    "mttr": "MTTR = unplanned stop time / failures = 42 / 2 min = 21 min"
   },
   "machine_name": "Palletizing robot"
  }
 ],
 "planned_downtime_minutes": 210.0,
 "data": {
  "runs": 21,
  "events": 28
 },
 "source": "ISO 22400-2:2014 KPIs for manufacturing operations management (availability, effectiveness, quality ratio, OEE index) and Nakajima, Introduction to TPM (1988). Planned downtime is excluded from availability."
};

export const DEMO_SUMMARY: KpiSummary = {
 "has_data": true,
 "window": {
  "start": "2026-11-30T00:00:00Z",
  "end": "2026-12-07T00:00:00Z",
  "days": 7.0
 },
 "current": {
  "key": "current",
  "label": "This period",
  "availability": 0.9657548125633232,
  "performance": 0.862704574066303,
  "quality": 0.9809930319944548,
  "oee": 0.8173252279635258,
  "inputs": {
   "period_minutes": 10080.0,
   "planned_downtime_minutes": 210.0,
   "planned_production_minutes": 9870.0,
   "unplanned_downtime_minutes": 338.0,
   "run_minutes": 9532.0,
   "total_count": 164466,
   "good_count": 161340,
   "scrap_count": 3126,
   "ideal_output_minutes": 8223.3,
   "periods": 21
  },
  "formula": {
   "availability": "Availability = run time / planned production time = 9532 / 9870 min = 96.6%",
   "performance": "Performance = ideal cycle time x total count / run time = 8223.3 / 9532 min = 86.3%",
   "quality": "Quality = good / total = 161340 / 164466 = 98.1%",
   "oee": "OEE = availability x performance x quality = 96.6% x 86.3% x 98.1% = 81.7%",
   "planned_production_time": "Planned production time = period time - planned downtime = 10080 - 210 min = 9870 min"
  },
  "warnings": [],
  "source": "ISO 22400-2:2014 KPIs for manufacturing operations management (availability, effectiveness, quality ratio, OEE index) and Nakajima, Introduction to TPM (1988). Planned downtime is excluded from availability."
 },
 "previous": {
  "key": "previous",
  "label": "Previous period",
  "availability": 0.9584599797365755,
  "performance": 0.8439006342494715,
  "quality": 0.9800458457029048,
  "oee": 0.7927051671732522,
  "inputs": {
   "period_minutes": 10080.0,
   "planned_downtime_minutes": 210.0,
   "planned_production_minutes": 9870.0,
   "unplanned_downtime_minutes": 410.0,
   "run_minutes": 9460.0,
   "total_count": 159666,
   "good_count": 156480,
   "scrap_count": 3186,
   "ideal_output_minutes": 7983.3,
   "periods": 21
  },
  "formula": {
   "availability": "Availability = run time / planned production time = 9460 / 9870 min = 95.8%",
   "performance": "Performance = ideal cycle time x total count / run time = 7983.3 / 9460 min = 84.4%",
   "quality": "Quality = good / total = 156480 / 159666 = 98.0%",
   "oee": "OEE = availability x performance x quality = 95.8% x 84.4% x 98.0% = 79.3%",
   "planned_production_time": "Planned production time = period time - planned downtime = 10080 - 210 min = 9870 min"
  },
  "warnings": [],
  "source": "ISO 22400-2:2014 KPIs for manufacturing operations management (availability, effectiveness, quality ratio, OEE index) and Nakajima, Introduction to TPM (1988). Planned downtime is excluded from availability."
 },
 "change": {
  "oee_points": 2.462006079027357,
  "availability_points": 0.7294832826747699,
  "performance_points": 1.8803939816831483,
  "quality_points": 0.09471862915499951,
  "direction": "up"
 },
 "top_loss": {
  "key": "mach-filler|JAM",
  "label": "Filler PLC cell \u00b7 JAM \u00b7 Bottle jam at infeed",
  "machine_id": "mach-filler",
  "machine_name": "Filler PLC cell",
  "machine_href": "/machines/mach-filler",
  "risk_score": 78,
  "reason_code": "JAM",
  "reason_text": "Bottle jam at infeed",
  "minutes": 144.0,
  "events": 7,
  "share": 0.4260355029585799,
  "cumulative_share": 0.4260355029585799,
  "line_id": "line-a1",
  "line_name": "Filler line 1"
 },
 "lines": [
  {
   "id": "line-a1",
   "name": "Filler line 1",
   "href": "/lines/line-a1/kpis",
   "oee": 0.8173252279635258,
   "availability": 0.9657548125633232,
   "performance": 0.862704574066303,
   "quality": 0.9809930319944548
  }
 ],
 "source": "ISO 22400-2:2014 KPIs for manufacturing operations management (availability, effectiveness, quality ratio, OEE index) and Nakajima, Introduction to TPM (1988). Planned downtime is excluded from availability."
};
