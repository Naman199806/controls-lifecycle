/** Offline sample of the roll-up (brief 219): three plants, week 2026-W50. Sample figures, not from any plant. */
import type { CompanyOverview, HelpRow, LineRow, Losses, OperationsPerson, PlantOverview, Totals, TotalsWithExclusions } from "./types";

type Seed = Partial<LineRow> & Pick<LineRow, "line_id" | "line_name">;

function row(s: Seed): LineRow {
  return {
    week: "2026-W50", status: "trusted", trust_reasons: [], sample: true, availability: 0.86, performance: 0.9, quality: 0.98,
    oee: 0.758, trend: [0.75, 0.76, 0.76, 0.758], planned_minutes: 4800, downtime_minutes: 420, recovered_minutes: 0,
    coverage_pct: 91, open_tickets: 2, overdue_tickets: 0, projects_at_risk: 0, ...s,
  };
}

const AKRON: LineRow[] = [
  row({ line_id: "line-a1", line_name: "Filler line 1", availability: 0.78, oee: 0.688, trend: [0.75, 0.75, 0.712, 0.688],
    planned_minutes: 9600, downtime_minutes: 1240, recovered_minutes: 64, coverage_pct: 88, open_tickets: 5, overdue_tickets: 3,
    projects_at_risk: 1 }),
  row({ line_id: "line-a2", line_name: "Packaging line 2", oee: 0.812, availability: 0.91, trend: [0.79, 0.8, 0.81, 0.812],
    planned_minutes: 4800, downtime_minutes: 265, recovered_minutes: 20, coverage_pct: 63.5, open_tickets: 1 }),
  row({ line_id: "line-a3", line_name: "Machining cell", status: "not_yet_trusted",
    trust_reasons: ["No data on 2 weekdays: 2026-12-09, 2026-12-10"], oee: 0.41, availability: 0.5, trend: [0.66, 0.67, 0.65, 0.41],
    planned_minutes: 2400, downtime_minutes: 610, coverage_pct: 72 }),
  row({ line_id: "line-a4", line_name: "Utilities and tool crib", status: "no_data", availability: null, performance: null,
    quality: null, oee: null, trend: [null, null, null, null], planned_minutes: 0, downtime_minutes: 0, coverage_pct: null,
    open_tickets: 0 }),
];
const TOLEDO: LineRow[] = [
  row({ line_id: "line-t1", line_name: "Blow moulder", status: "not_yet_trusted",
    trust_reasons: ["No production counts for this week"], availability: null, performance: null, quality: null, oee: null,
    trend: [null, null, null, null], planned_minutes: 0, downtime_minutes: 180, coverage_pct: 0 }),
];
const DAYTON: LineRow[] = [
  row({ line_id: "line-d1", line_name: "Extruder 1", oee: 0.72, availability: 0.84, trend: [0.7, 0.71, 0.72, 0.72],
    planned_minutes: 9000, downtime_minutes: 700, recovered_minutes: 35 }),
  row({ line_id: "line-d2", line_name: "Extruder 2", oee: 0.52, availability: 0.66, trend: [0.61, 0.62, 0.55, 0.52],
    planned_minutes: 3000, downtime_minutes: 805, coverage_pct: 74, open_tickets: 4, overdue_tickets: 1 }),
];
const PLANTS = [
  { plant_id: "plant-dayton", plant_name: "Dayton Extrusion", lines: DAYTON },
  { plant_id: "plant-akron", plant_name: "Akron Assembly", lines: AKRON },
  { plant_id: "plant-toledo", plant_name: "Toledo (new site)", lines: TOLEDO },
];

const KPIS = ["availability", "performance", "quality", "oee"] as const;

function weighted(rows: LineRow[], pick: (r: LineRow) => number | null): number | null {
  const got = rows.filter((r) => pick(r) != null && r.planned_minutes > 0);
  const w = got.reduce((n, r) => n + r.planned_minutes, 0);
  return w ? got.reduce((n, r) => n + (pick(r) as number) * r.planned_minutes, 0) / w : null;
}

function totals(rows: LineRow[]): Totals {
  const sum = (pick: (r: LineRow) => number) => rows.reduce((n, r) => n + pick(r), 0);
  const covered = rows.filter((r) => r.coverage_pct != null);
  const down = covered.reduce((n, r) => n + r.downtime_minutes, 0);
  return {
    ...(Object.fromEntries(KPIS.map((k) => [k, weighted(rows, (r) => r[k])])) as Pick<Totals, (typeof KPIS)[number]>),
    trend: [0, 1, 2, 3].map((i) => weighted(rows, (r) => r.trend[i])),
    planned_minutes: sum((r) => r.planned_minutes), downtime_minutes: sum((r) => r.downtime_minutes),
    recovered_minutes: sum((r) => r.recovered_minutes),
    coverage_pct: down ? covered.reduce((n, r) => n + (r.coverage_pct as number) * r.downtime_minutes, 0) / down : null,
    open_tickets: sum((r) => r.open_tickets), overdue_tickets: sum((r) => r.overdue_tickets),
    projects_at_risk: sum((r) => r.projects_at_risk), lines_counted: rows.length,
  };
}

function withExclusions(rows: LineRow[], plantOf: (r: LineRow) => string): TotalsWithExclusions {
  return {
    ...totals(rows.filter((r) => r.status === "trusted")),
    excluded: rows.filter((r) => r.status === "not_yet_trusted")
      .map((r) => ({ line_id: r.line_id, name: r.line_name, plant_name: plantOf(r), reasons: r.trust_reasons })),
    no_data: rows.filter((r) => r.status === "no_data").map((r) => r.line_name),
  };
}

const HELP: HelpRow[] = [
  { line_id: "line-d2", line_name: "Extruder 2", plant_id: "plant-dayton", plant_name: "Dayton Extrusion", trusted: true, flags: [
    { kind: "oee_fall", reason: "OEE fell 3 points or more for 2 weeks: 55.0% and 52.0% against 61.5% in the weeks before" },
    { kind: "coverage", reason: "Only 74.0% of stop minutes have a reason (needs 80%)" } ] },
  { line_id: "line-a1", line_name: "Filler line 1", plant_id: "plant-akron", plant_name: "Akron Assembly", trusted: true, flags: [
    { kind: "oee_fall", reason: "OEE fell 3 points or more for 2 weeks: 71.2% and 68.8% against 75.0% in the weeks before" },
    { kind: "overdue", reason: "3 overdue tickets (more than 2)" } ] },
  { line_id: "line-a2", line_name: "Packaging line 2", plant_id: "plant-akron", plant_name: "Akron Assembly", trusted: true,
    flags: [{ kind: "coverage", reason: "Only 63.5% of stop minutes have a reason (needs 80%)" }] },
  { line_id: "line-t1", line_name: "Blow moulder", plant_id: "plant-toledo", plant_name: "Toledo (new site)", trusted: false,
    flags: [{ kind: "coverage", reason: "Only 0.0% of stop minutes have a reason (needs 80%)" }] },
];

type Loss = [key: string, label: string, lines: [LineRow, number][]];

function losses(plant: string, big: Loss[], reasons: [string, [LineRow, number][]][]): Losses {
  const of = (lines: [LineRow, number][]) => ({
    minutes: lines.reduce((n, [, m]) => n + m, 0),
    lines: lines.map(([l, minutes]) => ({ line_id: l.line_id, line_name: l.line_name, plant_name: plant, minutes })),
  });
  const rows = big.map(([key, label, lines]) => ({ key, label, ...of(lines) }));
  return { big_losses: rows, reasons: reasons.map(([label, lines]) => ({ label, ...of(lines) })),
    total_minutes: rows.reduce((n, r) => n + r.minutes, 0) };
}

const [A1, A2] = AKRON;
const [D1, D2] = DAYTON;
const PLANT_LOSSES: Record<string, Losses> = {
  "plant-akron": losses("Akron Assembly", [
    ["equipment_failure", "Equipment failure", [[A1, 780], [A2, 125]]],
    ["setup_adjustment", "Setup and adjustment", [[A1, 320], [A2, 140]]],
  ], [["Capper jam", [[A1, 540]]], ["Changeover", [[A1, 320], [A2, 140]]]]),
  "plant-dayton": losses("Dayton Extrusion", [
    ["equipment_failure", "Equipment failure", [[D2, 605], [D1, 300]]],
    ["setup_adjustment", "Setup and adjustment", [[D1, 400], [D2, 200]]],
  ], [["Die blockage", [[D2, 605]]], ["Die change", [[D1, 400], [D2, 200]]]]),
};

/** One sample line of the roll-up, so another page's sample of the same line and week shows the same figures (brief 273). */
export function sampleLine(lineId: string): LineRow | undefined {
  return PLANTS.flatMap((p) => p.lines).find((l) => l.line_id === lineId);
}

export function samplePlant(plantId: string): PlantOverview {
  const p = PLANTS.find((x) => x.plant_id === plantId) ?? { plant_id: plantId, plant_name: "Plant", lines: [] };
  return {
    plant_id: p.plant_id, plant_name: p.plant_name, lines: p.lines, totals: withExclusions(p.lines, () => p.plant_name),
    help: HELP.filter((h) => h.plant_id === p.plant_id),
    losses: PLANT_LOSSES[p.plant_id] ?? { big_losses: [], reasons: [], total_minutes: 0 }, truncated: false,
  };
}

export function sampleCompany(): CompanyOverview {
  // The API's rule: one untrusted line keeps its whole plant out of the company total.
  const plants = PLANTS.map((p) => {
    const why = p.lines.flatMap((l) => l.trust_reasons.map((r) => `${l.line_name}: ${r}`));
    return { plant_id: p.plant_id, plant_name: p.plant_name, trusted: why.length === 0, trust_reasons: why,
      lines: p.lines.length, totals: totals(p.lines.filter((l) => l.status !== "no_data")) };
  });
  const counted = PLANTS.filter((p) => plants.some((x) => x.plant_id === p.plant_id && x.trusted));
  return {
    plants, totals: { ...totals(counted.flatMap((p) => p.lines)), excluded: [], no_data: [] },
    excluded_plants: plants.filter((p) => !p.trusted)
      .map((p) => ({ plant_id: p.plant_id, plant_name: p.plant_name, reasons: p.trust_reasons })),
    losses: PLANT_LOSSES["plant-dayton"], help: HELP, truncated: false,
  };
}

let ops: OperationsPerson[] = [
  { user_id: "u-1", name: "Erin Walsh", tenant_role: "owner", operations: false },
  { user_id: "u-2", name: "Ravi Shah", tenant_role: "member", operations: true },
];

export function sampleOperations(userId?: string, on?: boolean): OperationsPerson[] {
  if (userId) ops = ops.map((p) => (p.user_id === userId ? { ...p, operations: !!on } : p));
  return ops;
}
