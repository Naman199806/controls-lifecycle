/**
 * Synthetic KPI check for mock mode (no API configured). Made-up shifts shaped like the public brick-plant data:
 * the plant's own numbers beside Racklore's, one shift that misses, and one double shift whose stop log covers
 * only the first shift (coverage warning). The arithmetic follows rules.kpi so the formulas read true.
 */
import type { KpiCheck, KpiCheckShift, KpiCheckTile, KpiCheckValue, KpiName } from "./types";

const TOL = 2;
const COVERAGE = "stops may be missing for part of this period: the stop log covers less than 60% of planned production time on a period over 1.5x a normal shift, so availability may read too high";

interface Day {
  date: string; shiftMin: number; plannedStopMin: number; lossMin: number; good: number; total: number;
  /** What the plant's system saw: its run time, its planned production time when it differs from ours, its performance. */
  plantRunMin: number; plantPptMin?: number; plantPerf: number;
  stops: number; firstStop: string; lastStopEnd: string; covered?: boolean;
}

/** Ten made-up shifts. The ideal cycle is derived from the plant's run time, as on the public data. */
const DAYS: Day[] = [
  { date: "2026-11-23", shiftMin: 495, plannedStopMin: 0, lossMin: 93.8, plantRunMin: 401.0, plantPerf: 0.927, good: 26350, total: 26416, stops: 12, firstStop: "07:15", lastStopEnd: "15:30" },
  { date: "2026-11-24", shiftMin: 495, plannedStopMin: 30, lossMin: 61.5, plantRunMin: 403.9, plantPerf: 0.944, good: 21490, total: 21594, stops: 9, firstStop: "07:15", lastStopEnd: "15:15" },
  { date: "2026-11-25", shiftMin: 495, plannedStopMin: 0, lossMin: 112.4, plantRunMin: 382.0, plantPerf: 0.957, good: 16700, total: 16812, stops: 10, firstStop: "07:15", lastStopEnd: "15:30" },
  { date: "2026-11-26", shiftMin: 465, plannedStopMin: 83, lossMin: 72.9, plantRunMin: 309.6, plantPerf: 0.911, good: 18555, total: 18601, stops: 7, firstStop: "07:27", lastStopEnd: "15:00" },
  { date: "2026-11-27", shiftMin: 495, plannedStopMin: 0, lossMin: 159.4, plantRunMin: 335.0, plantPerf: 0.889, good: 19568, total: 19633, stops: 13, firstStop: "07:15", lastStopEnd: "15:30" },
  { date: "2026-11-30", shiftMin: 495, plannedStopMin: 40, lossMin: 221.2, plantRunMin: 243.5, plantPerf: 0.902, good: 14039, total: 14100, stops: 12, firstStop: "07:15", lastStopEnd: "15:30" },
  { date: "2026-12-01", shiftMin: 990, plannedStopMin: 0, lossMin: 95.8, plantRunMin: 409.8, plantPerf: 0.934, good: 24587, total: 24620, stops: 11, firstStop: "07:15", lastStopEnd: "15:30", covered: false },
  { date: "2026-12-02", shiftMin: 495, plannedStopMin: 0, lossMin: 49.6, plantRunMin: 445.9, plantPerf: 0.948, good: 24031, total: 24090, stops: 7, firstStop: "07:15", lastStopEnd: "15:30" },
  { date: "2026-12-03", shiftMin: 495, plannedStopMin: 88, lossMin: 55.5, plantRunMin: 351.2, plantPptMin: 422, plantPerf: 0.921, good: 20201, total: 20290, stops: 7, firstStop: "07:15", lastStopEnd: "15:15" },
  { date: "2026-12-04", shiftMin: 465, plannedStopMin: 0, lossMin: 92.6, plantRunMin: 372.6, plantPerf: 0.917, good: 22346, total: 22380, stops: 9, firstStop: "07:15", lastStopEnd: "15:00" },
];

const r6 = (x: number) => Math.round(x * 1e6) / 1e6;
const fmt = (x: number) => (Number.isInteger(x) ? String(x) : String(Math.round(x * 1000) / 1000));
const p1 = (x: number) => `${(x * 100).toFixed(1)}%`;

function shift(d: Day, i: number): KpiCheckShift {
  const ppt = d.shiftMin - d.plannedStopMin;
  const run = ppt - d.lossMin;
  // Ideal cycle = plant run time / plant ideal quantity, so ideal output time = plant run time x plant performance.
  const idealMin = r6(d.plantRunMin * d.plantPerf);
  const ours = { availability: run / ppt, performance: idealMin / run, quality: d.good / d.total, oee: 0 };
  ours.oee = ours.availability * ours.performance * ours.quality;
  const pa = d.plantRunMin / (d.plantPptMin ?? ppt);
  const plant = { availability: r6(pa), performance: d.plantPerf, quality: r6(d.good / d.total), oee: r6(pa * d.plantPerf * (d.good / d.total)) };
  const kpis: KpiName[] = ["availability", "performance", "quality", "oee"];
  const values: KpiCheckValue[] = kpis.map((k) => {
    const diff = r6((ours[k] - plant[k]) * 100);
    return { kpi: k, plant: plant[k], racklore: r6(ours[k]), difference_points: diff, within_tolerance: Math.abs(diff) <= TOL };
  });
  const start = `${d.date}T07:15:00Z`;
  const end = new Date(Date.parse(start) + d.shiftMin * 60_000).toISOString().replace(".000Z", "Z");
  return {
    key: `${start}|line|${i}`, label: d.date, start, end, values,
    misses: values.filter((v) => v.within_tolerance === false).map((v) => v.kpi),
    stops_logged: d.stops, first_stop: `${d.date}T${d.firstStop}:00Z`, last_stop_end: `${d.date}T${d.lastStopEnd}:00Z`,
    coverage_warning: d.covered === false ? COVERAGE : null, ideal_cycle_basis: "derived",
    inputs: {
      period_minutes: d.shiftMin, planned_downtime_minutes: d.plannedStopMin, planned_production_minutes: ppt,
      unplanned_downtime_minutes: d.lossMin, run_minutes: Number(fmt(run)), total_count: d.total,
      good_count: d.good, scrap_count: d.total - d.good, ideal_output_minutes: idealMin, periods: 1,
    },
    formula: {
      availability: `Availability = run time / planned production time = ${fmt(run)} / ${fmt(ppt)} min = ${p1(ours.availability)}`,
      performance: `Performance = ideal cycle time x total count / run time = ${fmt(idealMin)} / ${fmt(run)} min = ${p1(ours.performance)}`,
      quality: `Quality = good / total = ${d.good} / ${d.total} = ${p1(ours.quality)}`,
      oee: `OEE = availability x performance x quality = ${p1(ours.availability)} x ${p1(ours.performance)} x ${p1(ours.quality)} = ${p1(ours.oee)}`,
      planned_production_time: `Planned production time = period time - planned downtime = ${fmt(d.shiftMin)} - ${fmt(d.plannedStopMin)} min = ${fmt(ppt)} min`,
    },
    warnings: [], ref: `OEEdataset.csv row ${i + 2}`,
  };
}

const LABEL: Record<KpiName, string> = { availability: "Availability", performance: "Performance", quality: "Quality", oee: "OEE" };

export function sampleKpiCheck(lineId: string, lineName: string, withPlant = true): KpiCheck {
  let shifts = DAYS.map(shift);
  if (!withPlant) {
    shifts = shifts.map((s) => ({ ...s, misses: [], values: s.values.map((v) => ({ ...v, plant: null, difference_points: null, within_tolerance: null })) }));
  }
  const tiles: KpiCheckTile[] = (["availability", "performance", "quality", "oee"] as KpiName[]).map((k) => {
    const vs = shifts.map((s) => s.values.find((v) => v.kpi === k)!).filter((v) => v.within_tolerance != null);
    const within = vs.filter((v) => v.within_tolerance).length;
    return {
      kpi: k, label: LABEL[k], compared: vs.length, within, share_within: vs.length ? within / vs.length : null,
      max_abs_difference_points: vs.length ? Math.max(...vs.map((v) => Math.abs(v.difference_points ?? 0))) : null,
      coverage_warnings: shifts.filter((s) => s.coverage_warning && s.values.find((v) => v.kpi === k)?.within_tolerance != null).length,
    };
  });
  return {
    line: { id: lineId, name: lineName },
    window: { start: `${DAYS[0].date}T00:00:00Z`, end: "2026-12-05T00:00:00Z" },
    has_plant_values: withPlant, tolerance_points: TOL, normal_period_minutes: 480, tiles, shifts,
    ideal_cycle_basis: "derived",
    independence: {
      availability: "Independent: Racklore's availability comes only from the imported stop log and the period length, never from the plant's availability.",
      performance: "Performance is not independent here: the ideal cycle time was derived from the plant's own run time (plant run time / plant ideal quantity), so performance and OEE mostly re-state the plant's numbers. OEE = good x ideal cycle / planned production time, so it checks planned production time and counts; availability is the independent check.",
      quality: "Independent: good / total from the imported counts.",
    },
    notes: withPlant
      ? ["1 shift may be missing stops for part of the period (coverage warning): its availability may read too high."]
      : ["This import has no plant-reported KPIs, so there is nothing to compare against: showing Racklore's values with their formulas only. Add availability, performance, quality or OEE columns to the counts export to check them."],
    data: { runs: shifts.length, events: shifts.reduce((n, s) => n + s.stops_logged, 0) },
    source: "Racklore values: ISO 22400-2:2014 KPIs for manufacturing operations management (availability, effectiveness, quality ratio, OEE index) and Nakajima, Introduction to TPM (1988). Planned downtime is excluded from availability. Compared with the plant's own reported values per period; within 2 percentage points counts as agreeing.",
  };
}
