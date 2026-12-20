// GENERATED from rules.live_kpi.live_numbers (synthetic line, minute 190 of an 8 h shift). Do not hand-edit numbers.
export const LIVE_KPI_FIXTURES = {
 "healthy": {
  "line": {
   "id": "sim-line",
   "name": "Line 1"
  },
  "as_of": "2026-12-01T09:10:00Z",
  "shift_start": "2026-12-01T06:00:00Z",
  "shift_end": "2026-12-01T14:00:00Z",
  "closed": false,
  "refresh_seconds": 10,
  "oee": {
   "availability": 0.8789473684210526,
   "performance": 0.9131736526946108,
   "quality": 0.9836065573770492,
   "oee": 0.7894736842105262,
   "formula": {
    "availability": "Availability = run time / planned production time = 167 / 190 min = 87.9%",
    "performance": "Performance = ideal cycle time x total count / run time = 152.5 / 167 min = 91.3%",
    "quality": "Quality = good / total = 3000 / 3050 = 98.4%",
    "oee": "OEE = availability x performance x quality = 87.9% x 91.3% x 98.4% = 78.9%",
    "planned_production_time": "Planned production time = period time - planned downtime = 190 - 0 min = 190 min",
    "run_time": "Run time = planned production time - unplanned downtime - planned stops counted in OEE = 190 - 23 - 0 min = 167 min"
   },
   "warnings": [],
   "source": "ISO 22400-2:2014 KPIs for manufacturing operations management (availability, effectiveness, quality ratio, OEE index) and Nakajima, Introduction to TPM (1988). Planned downtime is excluded from availability.",
   "inputs": {
    "period_minutes": 190.0,
    "planned_downtime_minutes": 0.0,
    "planned_production_minutes": 190.0,
    "unplanned_downtime_minutes": 23.0,
    "run_minutes": 167.0,
    "total_count": 3050,
    "good_count": 3000,
    "scrap_count": 50,
    "ideal_output_minutes": 152.5,
    "periods": 1,
    "planned_loss_minutes": 0.0
   }
  },
  "machines": [
   {
    "id": "capper",
    "name": "Capper",
    "state": "running",
    "since": "2026-12-01T07:48:00Z",
    "oee": {
     "availability": 0.9578947368421052,
     "performance": 0.8379120879120879,
     "quality": 0.9836065573770492,
     "oee": 0.7894736842105263,
     "formula": {
      "availability": "Availability = run time / planned production time = 182 / 190 min = 95.8%",
      "performance": "Performance = ideal cycle time x total count / run time = 152.5 / 182 min = 83.8%",
      "quality": "Quality = good / total = 3000 / 3050 = 98.4%",
      "oee": "OEE = availability x performance x quality = 95.8% x 83.8% x 98.4% = 78.9%",
      "planned_production_time": "Planned production time = period time - planned downtime = 190 - 0 min = 190 min",
      "run_time": "Run time = planned production time - unplanned downtime - planned stops counted in OEE = 190 - 8 - 0 min = 182 min"
     },
     "warnings": [],
     "source": "ISO 22400-2:2014 KPIs for manufacturing operations management (availability, effectiveness, quality ratio, OEE index) and Nakajima, Introduction to TPM (1988). Planned downtime is excluded from availability.",
     "inputs": {
      "period_minutes": 190.0,
      "planned_downtime_minutes": 0.0,
      "planned_production_minutes": 190.0,
      "unplanned_downtime_minutes": 8.0,
      "run_minutes": 182.0,
      "total_count": 3050,
      "good_count": 3000,
      "scrap_count": 50,
      "ideal_output_minutes": 152.5,
      "periods": 1,
      "planned_loss_minutes": 0.0
     }
    }
   },
   {
    "id": "filler",
    "name": "Filler",
    "state": "running",
    "since": "2026-12-01T07:15:00Z",
    "oee": {
     "availability": 0.9210526315789473,
     "performance": 0.9028571428571428,
     "quality": 0.9810126582278481,
     "oee": 0.8157894736842105,
     "formula": {
      "availability": "Availability = run time / planned production time = 175 / 190 min = 92.1%",
      "performance": "Performance = ideal cycle time x total count / run time = 158.0 / 175 min = 90.3%",
      "quality": "Quality = good / total = 3100 / 3160 = 98.1%",
      "oee": "OEE = availability x performance x quality = 92.1% x 90.3% x 98.1% = 81.6%",
      "planned_production_time": "Planned production time = period time - planned downtime = 190 - 0 min = 190 min",
      "run_time": "Run time = planned production time - unplanned downtime - planned stops counted in OEE = 190 - 15 - 0 min = 175 min"
     },
     "warnings": [],
     "source": "ISO 22400-2:2014 KPIs for manufacturing operations management (availability, effectiveness, quality ratio, OEE index) and Nakajima, Introduction to TPM (1988). Planned downtime is excluded from availability.",
     "inputs": {
      "period_minutes": 190.0,
      "planned_downtime_minutes": 0.0,
      "planned_production_minutes": 190.0,
      "unplanned_downtime_minutes": 15.0,
      "run_minutes": 175.0,
      "total_count": 3160,
      "good_count": 3100,
      "scrap_count": 60,
      "ideal_output_minutes": 158.0,
      "periods": 1,
      "planned_loss_minutes": 0.0
     }
    }
   }
  ],
  "act_now": null,
  "plan": {
   "total": 8000,
   "expected_now": 3166.7,
   "actual": 3050
  },
  "thresholds": {
   "default_stop_minutes": 10.0,
   "behind_plan_pct": 10.0,
   "min_history": 3
  },
  "reconciliation": {
   "checked": true,
   "ok": true,
   "difference": -5,
   "difference_pct": 0.1637,
   "health_item": null
  },
  "source": "Same formulas as the daily OEE (rules.kpi): availability x performance x quality over the part of the shift that has happened. Machine states come from the edge's fixed state rules (brief 283)."
 },
 "stopped": {
  "line": {
   "id": "sim-line",
   "name": "Line 1"
  },
  "as_of": "2026-12-01T09:10:00Z",
  "shift_start": "2026-12-01T06:00:00Z",
  "shift_end": "2026-12-01T14:00:00Z",
  "closed": false,
  "refresh_seconds": 10,
  "oee": {
   "availability": 0.5894736842105263,
   "performance": 1.2053571428571428,
   "quality": 0.9814814814814815,
   "oee": 0.6973684210526315,
   "formula": {
    "availability": "Availability = run time / planned production time = 112 / 190 min = 58.9%",
    "performance": "Performance = ideal cycle time x total count / run time = 135.0 / 112 min = 120.5%",
    "quality": "Quality = good / total = 2650 / 2700 = 98.1%",
    "oee": "OEE = availability x performance x quality = 58.9% x 120.5% x 98.1% = 69.7%",
    "planned_production_time": "Planned production time = period time - planned downtime = 190 - 0 min = 190 min",
    "run_time": "Run time = planned production time - unplanned downtime - planned stops counted in OEE = 190 - 78 - 0 min = 112 min"
   },
   "warnings": [
    "performance is above 100%: the ideal cycle time is probably too slow; check it"
   ],
   "source": "ISO 22400-2:2014 KPIs for manufacturing operations management (availability, effectiveness, quality ratio, OEE index) and Nakajima, Introduction to TPM (1988). Planned downtime is excluded from availability.",
   "inputs": {
    "period_minutes": 190.0,
    "planned_downtime_minutes": 0.0,
    "planned_production_minutes": 190.0,
    "unplanned_downtime_minutes": 78.0,
    "run_minutes": 112.0,
    "total_count": 2700,
    "good_count": 2650,
    "scrap_count": 50,
    "ideal_output_minutes": 135.0,
    "periods": 1,
    "planned_loss_minutes": 0.0
   }
  },
  "machines": [
   {
    "id": "capper",
    "name": "Capper",
    "state": "running",
    "since": "2026-12-01T07:48:00Z",
    "oee": {
     "availability": 0.9578947368421052,
     "performance": 0.7417582417582418,
     "quality": 0.9814814814814815,
     "oee": 0.6973684210526316,
     "formula": {
      "availability": "Availability = run time / planned production time = 182 / 190 min = 95.8%",
      "performance": "Performance = ideal cycle time x total count / run time = 135.0 / 182 min = 74.2%",
      "quality": "Quality = good / total = 2650 / 2700 = 98.1%",
      "oee": "OEE = availability x performance x quality = 95.8% x 74.2% x 98.1% = 69.7%",
      "planned_production_time": "Planned production time = period time - planned downtime = 190 - 0 min = 190 min",
      "run_time": "Run time = planned production time - unplanned downtime - planned stops counted in OEE = 190 - 8 - 0 min = 182 min"
     },
     "warnings": [],
     "source": "ISO 22400-2:2014 KPIs for manufacturing operations management (availability, effectiveness, quality ratio, OEE index) and Nakajima, Introduction to TPM (1988). Planned downtime is excluded from availability.",
     "inputs": {
      "period_minutes": 190.0,
      "planned_downtime_minutes": 0.0,
      "planned_production_minutes": 190.0,
      "unplanned_downtime_minutes": 8.0,
      "run_minutes": 182.0,
      "total_count": 2700,
      "good_count": 2650,
      "scrap_count": 50,
      "ideal_output_minutes": 135.0,
      "periods": 1,
      "planned_loss_minutes": 0.0
     }
    }
   },
   {
    "id": "filler",
    "name": "Filler",
    "state": "stopped",
    "since": "2026-12-01T08:00:00Z",
    "oee": {
     "availability": 0.631578947368421,
     "performance": 1.15,
     "quality": 0.9782608695652174,
     "oee": 0.7105263157894737,
     "formula": {
      "availability": "Availability = run time / planned production time = 120 / 190 min = 63.2%",
      "performance": "Performance = ideal cycle time x total count / run time = 138.0 / 120 min = 115.0%",
      "quality": "Quality = good / total = 2700 / 2760 = 97.8%",
      "oee": "OEE = availability x performance x quality = 63.2% x 115.0% x 97.8% = 71.1%",
      "planned_production_time": "Planned production time = period time - planned downtime = 190 - 0 min = 190 min",
      "run_time": "Run time = planned production time - unplanned downtime - planned stops counted in OEE = 190 - 70 - 0 min = 120 min"
     },
     "warnings": [
      "performance is above 100%: the ideal cycle time is probably too slow; check it"
     ],
     "source": "ISO 22400-2:2014 KPIs for manufacturing operations management (availability, effectiveness, quality ratio, OEE index) and Nakajima, Introduction to TPM (1988). Planned downtime is excluded from availability.",
     "inputs": {
      "period_minutes": 190.0,
      "planned_downtime_minutes": 0.0,
      "planned_production_minutes": 190.0,
      "unplanned_downtime_minutes": 70.0,
      "run_minutes": 120.0,
      "total_count": 2760,
      "good_count": 2700,
      "scrap_count": 60,
      "ideal_output_minutes": 138.0,
      "periods": 1,
      "planned_loss_minutes": 0.0
     }
    }
   }
  ],
  "act_now": {
   "kind": "machine_stopped",
   "title": "Filler has been stopped 70 min (JAM)",
   "why": "Stopped 70 min; the usual fix time is 15 min.",
   "machine_id": "filler",
   "stopped_minutes": 70,
   "usual_minutes": 15.0,
   "behind_pct": null,
   "last_fix": {
    "what": "Replaced infeed star wheel and cleared the jam",
    "cause": "Worn star wheel",
    "minutes": 12,
    "fixed_by": "Priya N",
    "fixed_at": "2026-11-30T06:00:00Z",
    "href": "/tickets/demo-1",
    "why": "Same machine, same fault code JAM"
   },
   "on_shift": [
    "Priya N",
    "Sam K"
   ],
   "ticket": {
    "line_id": "sim-line",
    "machine_id": "filler",
    "fault_code": "JAM",
    "title": "Filler stopped 70 min: JAM"
   }
  },
  "plan": {
   "total": 9000,
   "expected_now": 3562.5,
   "actual": 2700
  },
  "thresholds": {
   "default_stop_minutes": 10.0,
   "behind_plan_pct": 10.0,
   "min_history": 3
  },
  "reconciliation": {
   "checked": true,
   "ok": false,
   "difference": -60,
   "difference_pct": 2.1739,
   "health_item": {
    "kind": "count_mismatch",
    "severity": "warning",
    "title": "Live count for Line 1 differs from the PLC's shift counter",
    "detail": "2026-12-01: live 2700, PLC 2760: 60 fewer (2.2% of the PLC count; the limit is 1%). Check the part-count mapping and any dropped data.",
    "machine": "Line 1",
    "day": "2026-12-01"
   }
  },
  "source": "Same formulas as the daily OEE (rules.kpi): availability x performance x quality over the part of the shift that has happened. Machine states come from the edge's fixed state rules (brief 283)."
 }
} as const;
