/** Offline demo of the KPI library (brief 224): the real catalog (catalog.json, checked against the server's) with a small
 *  labelled sample for one line, held in the tab. KPIs the sample has no data for say "No data yet". */
import catalog from "./catalog.json" with { type: "json" };   // same form as metric-source/definitions, or it is bundled twice
import type { CustomIn, Detail, KpiDef, Library, Preview, Value } from "./types";

const WEEKS = ["2026-11-23", "2026-11-30", "2026-12-07", "2026-12-14"];
const MONTH = { month_start: "2026-11-01", month_end: "2026-12-01" };
const OWNER = { line: ["mock-line-2", "Line 2"], machine: ["mock-filler", "Filler"], department: ["mock-dept", "Lakeside plant"] } as const;

/** key -> four weeks of sample values, coverage and the inputs of the newest one */
const SAMPLE: Record<string, { values: number[]; coverage?: number; inputs: string; hint?: string }> = {
  oee: { values: [58.4, 61.2, 60.7, 63.9], inputs: "availability x performance x quality" },
  availability: { values: [78.1, 80.4, 79.6, 82.5], inputs: "run minutes 1980, planned production minutes 2400" },
  performance: { values: [77.4, 78.9, 78.8, 79.8], inputs: "ideal minutes 1580, run minutes 1980" },
  quality_rate: { values: [96.6, 96.4, 96.8, 97.0], inputs: "good count 23280, total count 24000" },
  scrap_pct: { values: [3.4, 3.6, 3.2, 3.0], inputs: "scrap count 720, total count 24000" },
  mttr: { values: [42, 38, 41, 33], inputs: "repair minutes 231, failures 7" },
  cost_of_downtime: { values: [9800, 8600, 8900, 7400], coverage: 80, inputs: "downtime cost 7400", hint: "Fed by Line data: the stop log and a downtime cost per hour on the machines." },
};
const TOTALS: Record<string, number> = { good_count: 93120, scrap_count: 2880, total_count: 96000, run_minutes: 7920, planned_production_minutes: 9600, ideal_minutes: 6320, unplanned_stop_minutes: 1240, stop_count: 37 };
const DAYS = 20;

const state: { custom: KpiDef[] } = { custom: [] };
const pause = () => new Promise<void>((r) => setTimeout(r, 40));

const base = (): KpiDef[] => (catalog.kpis as unknown as KpiDef[]).map((k) => ({ ...k, definition: null, custom: false }));

function kindOf(k: KpiDef): keyof typeof OWNER { return (k.owner_kind in OWNER ? k.owner_kind : "line") as keyof typeof OWNER; }

function series(k: KpiDef): Value[] {
  const [id, name] = OWNER[kindOf(k)];
  const s = SAMPLE[k.key];
  const row = { kpi_key: k.key, owner_kind: kindOf(k), owner_id: id, owner_name: name, plant_id: "mock-plant" };
  return WEEKS.map((period_start, i): Value => s
    ? { ...row, period_start, value: s.values[i], status: s.coverage ? "partial" : "live", coverage_pct: s.coverage ?? 100, feed_hint: s.coverage ? s.hint ?? "" : "", inputs: i === WEEKS.length - 1 ? s.inputs : "" }
    : { ...row, period_start, value: null, status: "no_data", coverage_pct: 0, feed_hint: k.feed_hint, inputs: "" });
}

function withCounts(k: KpiDef): KpiDef {
  const last = series(k)[WEEKS.length - 1];
  return { ...k, counts: { live: 0, partial: 0, no_data: 0, [last.status]: 1 } };
}

const all = () => [...base(), ...state.custom];

function measured(body: CustomIn): number | null {
  const v = body.measures.map((m) => TOTALS[m] ?? 0);
  if (body.op === "sum") return v.reduce((a, b) => a + b, 0);
  if (body.op === "average") return v[0] / DAYS;
  const den = body.op === "ratio" ? v[1] : TOTALS.good_count;
  return den ? v[0] / den : null;
}

function formulaText(body: CustomIn): string {
  const names = body.measures.map((m) => (catalog.measures as Record<string, string>)[m] ?? m);
  if (body.op === "average") return `${names[0]}, average per day with data`;
  if (body.op === "per_unit") return `${names[0]} / good units`;
  return names.join(body.op === "sum" ? " + " : " / ");
}

export const mockKpis = {
  async library(): Promise<Library> {
    await pause();
    return { departments: catalog.departments, measures: catalog.measures, kpis: all().map(withCounts), computed_at: "2026-12-15T06:20:00Z", can_admin: true };
  },
  async detail(key: string): Promise<Detail> {
    await pause();
    const k = all().find((x) => x.key === key);
    if (!k) throw Object.assign(new Error("No such KPI"), { status: 404, detail: "No such KPI" });
    const trend = series(k);
    const last = trend[trend.length - 1];
    return { kpi: withCounts(k), owners: [last], selected_owner_id: last.owner_id, trend };
  },
  async preview(body: CustomIn): Promise<Preview> {
    await pause();
    const value = measured(body);
    const inputs = body.measures.map((m) => `${(catalog.measures as Record<string, string>)[m] ?? m} ${TOTALS[m] ?? 0}`).join(", ");
    const [owner_id, name] = OWNER[(body.owner_kind ?? "line") as keyof typeof OWNER];
    return { ...MONTH, formula_text: formulaText(body), owners: [{ owner_id, name, value: value === null ? null : Math.round(value * 10000) / 10000, days_with_data: DAYS, formula: `${inputs} -> ${value === null ? "no number" : value.toPrecision(4)}` }] };
  },
  async create(body: CustomIn): Promise<KpiDef> {
    await pause();
    const key = `custom_demo${state.custom.length + 1}`;
    const def: KpiDef = {
      key, name: body.name.trim(), department_key: body.department_key, unit: body.unit ?? "", direction: body.direction, grain: "day",
      owner_kind: body.owner_kind ?? "line", owner_kinds: [body.owner_kind ?? "line"], formula_text: formulaText(body),
      source: "Custom KPI of your company (not a published standard)", data_needed: "production counts and the stop log", module: "line_data",
      module_name: "Line data", module_href: "/add-data", feed_hint: "Fed by Line data: production counts and the stop log.",
      custom: true, definition: body.definition.trim(),
    };
    state.custom = [...state.custom, def];
    return def;
  },
  async remove(key: string): Promise<void> {
    await pause();
    state.custom = state.custom.filter((c) => c.key !== key);
  },
};
