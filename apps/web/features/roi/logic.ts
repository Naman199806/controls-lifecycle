/** Downtime cost and ROI (brief 134). `calculateRoi` mirrors `rules.roi.calculate` for offline (mock) mode, in the
 *  same operation order; with an API configured the app asks POST /public/roi instead. `roi-vectors.json` comes from
 *  the Python module and pins this mirror (logic.test.ts). `baselineFromLine` turns a line's own downtime events into
 *  the calculator's starting numbers; a person can change every one of them. */
import type { LineKpis } from "@/features/kpis/types";
import type { RoiBaseline, RoiCostSource, RoiFormula, RoiIndustry, RoiInputs, RoiResult, RoiSource } from "./types";

export const CALCULATOR_VERSION = "roi-1.0";
export const ASSUMPTION_LABEL = "assumption, adjust to your plant";
/** Mirrors rules.pricing.PRICE_BOOK. */
export const BOOK = { first_line: 6000, extra_line: 3000, pilot_days: 30, max_lines: 200 } as const;
const WEEKS_PER_YEAR = 52;

export const DEFAULT_INPUTS: RoiInputs = {
  industry: "industrial", cost_per_hour: null, stops_per_month: 20, minutes_to_fix: 30, repeat_share_pct: 30, lines: 1,
  fix_time_reduction_pct: 20, repeat_reduction_pct: 25,
};

export const SOURCES: Record<string, RoiSource> = {
  "siemens-tcod-2024": {
    source_id: "siemens-tcod-2024", publisher: "Siemens", title: "The True Cost of Downtime 2024", year: 2024,
    url: "https://assets.new.siemens.com/siemens/assets/api/uuid:1b43afb5-2d07-47f7-9eb7-893fe7d0bc59/TCOD-2024_original.pdf",
  },
  "siemens-tcod-2024-fmcg": {
    source_id: "siemens-tcod-2024-fmcg", publisher: "Siemens",
    title: "The true cost of an hour's downtime: an industry analysis (blog summary of TCOD 2024, July 2024)", year: 2024,
    url: "https://blog.siemens.com/2024/07/the-true-cost-of-an-hours-downtime-an-industry-analysis/",
  },
  "abb-value-of-reliability": {
    source_id: "abb-value-of-reliability", publisher: "ABB", title: "ABB news release on the cost of unplanned downtime", year: null,
    url: "https://new.abb.com/news/detail/129763",
  },
};

export interface IndustryOption { key: RoiIndustry; label: string; cost_per_hour: number | null; source_id: string | null; citation: string }
export const INDUSTRIES: IndustryOption[] = [
  { key: "industrial", label: "Other industrial", cost_per_hour: 10_000, source_id: "abb-value-of-reliability",
    citation: "ABB news release: most industrial respondents put sudden downtime at $10,000 to $500,000 per hour. The default is the low end of that range." },
  { key: "fmcg", label: "FMCG / consumer packaged goods", cost_per_hour: 36_000, source_id: "siemens-tcod-2024-fmcg",
    citation: "Siemens, The True Cost of Downtime 2024 (blog summary, July 2024): FMCG/CPG, about $36,000 per hour of downtime." },
  { key: "automotive", label: "Automotive", cost_per_hour: 2_300_000, source_id: "siemens-tcod-2024",
    citation: "Siemens, The True Cost of Downtime 2024: Automotive, $2.3 million per hour of downtime." },
  { key: "custom", label: "Your own figure", cost_per_hour: null, source_id: null, citation: "Your own cost per downtime hour." },
];
const OWN_FIGURE: RoiCostSource = { source_id: "plant", citation: "Your plant's own cost per downtime hour.", url: null };

export const NOTES = [
  "An estimate for planning, not a guarantee. Every input and assumption above is editable.",
  "The Racklore effects are assumptions with conservative defaults, not measured results.",
  "Benchmark costs come from surveys of large manufacturers; your own cost per hour may be far lower. Enter your own figure when you have it.",
  "Read-only: Racklore reads your files and systems and never writes to a PLC, MES or CMMS.",
];

export class RoiInputError extends Error {
  constructor(message: string, readonly field: string) { super(message); }
}

const roundMoney = (v: number) => Math.floor(v + 0.5);
const round2 = (v: number) => Math.floor(v * 100 + 0.5) / 100;
const num = (v: number) => String(v);
export const money = (v: number) => `$${roundMoney(v).toLocaleString("en-US")}`;
export const linePrice = (n: number) => BOOK.first_line + (n - 1) * BOOK.extra_line;
const weeksWord = (w: number) => (w === 1 ? "week" : "weeks");

export function paybackWeeks(price: number, saving: number): number | null {
  if (saving <= 0) return null;
  return Math.ceil((price * WEEKS_PER_YEAR * 10) / saving - 1e-9) / 10;
}

function check(name: string, v: unknown, lo: number, hi: number): number {
  const label = name.replace(/_/g, " ");
  if (typeof v !== "number" || !Number.isFinite(v)) throw new RoiInputError(`${label} must be a number`, name);
  if (v < lo || v > hi) throw new RoiInputError(`${label} must be ${lo} to ${hi}`, name);
  return v;
}

function hoursAfter(stopsYear: number, minutes: number, repeat: number, fixPct: number, repPct: number) {
  const stopsAfter = stopsYear * (1 - (repeat / 100) * (repPct / 100));
  const minutesAfter = minutes * (1 - fixPct / 100);
  return { stopsAfter, minutesAfter, hours: (stopsAfter * minutesAfter) / 60 };
}

/** Same numbers, labels and text as rules.roi.calculate. Throws RoiInputError naming the field. */
export function calculateRoi(inp: RoiInputs): RoiResult {
  const stops = check("stops_per_month", inp.stops_per_month, 0, 10_000);
  const minutes = check("minutes_to_fix", inp.minutes_to_fix, 0, 10_080);
  const repeat = check("repeat_share_pct", inp.repeat_share_pct, 0, 100);
  const fixPct = check("fix_time_reduction_pct", inp.fix_time_reduction_pct, 0, 100);
  const repPct = check("repeat_reduction_pct", inp.repeat_reduction_pct, 0, 100);
  const lines = inp.lines;
  if (!Number.isInteger(lines) || lines < 1 || lines > BOOK.max_lines) {
    throw new RoiInputError(`lines must be 1 to ${BOOK.max_lines}`, "lines");
  }
  const ind = INDUSTRIES.find((i) => i.key === inp.industry);
  if (!ind) throw new RoiInputError(`industry must be one of ${INDUSTRIES.map((i) => i.key).join(", ")}`, "industry");
  let cph: number;
  let costSource: RoiCostSource;
  if (inp.cost_per_hour != null) {
    cph = check("cost_per_hour", inp.cost_per_hour, 0, 100_000_000);
    costSource = OWN_FIGURE;
  } else if (ind.cost_per_hour == null || ind.source_id == null) {
    throw new RoiInputError("enter your cost per hour of downtime", "cost_per_hour");
  } else {
    cph = ind.cost_per_hour;
    costSource = { source_id: ind.source_id, citation: ind.citation, url: SOURCES[ind.source_id].url };
  }

  const stopsYear = stops * 12 * lines;
  const hoursToday = (stopsYear * minutes) / 60;
  const costToday = roundMoney(hoursToday * cph);
  const after = hoursAfter(stopsYear, minutes, repeat, fixPct, repPct);
  const hoursSaved = hoursToday - after.hours;
  const saving = roundMoney(hoursSaved * cph);
  const price = linePrice(lines);
  const weeks = paybackWeeks(price, saving);

  const halfFix = fixPct / 2;
  const halfRep = repPct / 2;
  const half = hoursAfter(stopsYear, minutes, repeat, halfFix, halfRep);
  const halfSaving = roundMoney((hoursToday - half.hours) * cph);
  const halfWeeks = paybackWeeks(price, halfSaving);
  const halfPayback = halfWeeks === null ? "no payback" : `payback in ${num(halfWeeks)} ${weeksWord(halfWeeks)}`;
  const s = lines === 1 ? "" : "s";

  const formulas: RoiFormula[] = [
    { key: "downtime_cost_today", label: "Downtime cost a year today",
      formula: "stops per month x 12 x lines x minutes to fix / 60 x cost per hour",
      filled: `${num(stops)} x 12 x ${lines} x ${num(minutes)} / 60 x ${money(cph)} = ${num(round2(hoursToday))} h x ${money(cph)} = ${money(costToday)}` },
    { key: "downtime_after", label: "Downtime hours a year with the assumed effects",
      formula: "stops a year x (1 - repeat share x repeat stop reduction) x minutes to fix x (1 - fix time reduction) / 60",
      filled: `${num(round2(stopsYear))} x (1 - ${num(repeat)}% x ${num(repPct)}%) x ${num(minutes)} x (1 - ${num(fixPct)}%) / 60 = ${num(round2(after.hours))} h` },
    { key: "saving_per_year", label: "Estimated saving a year",
      formula: "(downtime hours today - downtime hours after) x cost per hour",
      filled: `(${num(round2(hoursToday))} - ${num(round2(after.hours))}) h x ${money(cph)} = ${money(saving)}` },
    { key: "price_per_year", label: "Racklore price a year", formula: "first line + (lines - 1) x each extra line",
      filled: `${money(BOOK.first_line)} + ${lines - 1} x ${money(BOOK.extra_line)} = ${money(price)} for ${lines} line${s}` },
    { key: "payback_weeks", label: "Payback", formula: "price a year / (saving a year / 52), rounded to the next tenth of a week",
      filled: weeks !== null ? `${money(price)} / (${money(saving)} / 52) = ${num(weeks)} ${weeksWord(weeks)}` : "no saving, so no payback" },
  ];

  return {
    industry: inp.industry, cost_per_hour: cph, cost_source: costSource, lines, stops_per_year: stopsYear,
    downtime_hours_today: round2(hoursToday), downtime_cost_today: costToday, stops_after: round2(after.stopsAfter),
    minutes_to_fix_after: round2(after.minutesAfter), downtime_hours_after: round2(after.hours),
    hours_saved: round2(hoursSaved), saving_per_year: saving, price_plan: "line", price_per_year: price,
    price_note: `First line free for ${BOOK.pilot_days} days. Then the per-line price from the Racklore price book; plant pricing after your pilot.`,
    payback_weeks: weeks,
    payback_text: weeks === null ? "No payback: these assumptions give no saving." : `Payback in ${num(weeks)} ${weeksWord(weeks)}.`,
    sensitivity: {
      fix_time_reduction_pct: halfFix, repeat_reduction_pct: halfRep, saving_per_year: halfSaving, payback_weeks: halfWeeks,
      text: `At half these effects (${num(halfFix)}% shorter fixes, ${num(halfRep)}% fewer repeat stops): saving ${money(halfSaving)} a year, ${halfPayback}.`,
    },
    assumptions: [
      { key: "fix_time_reduction_pct", name: "Minutes to fix reduced by", value: fixPct, unit: "percent", label: ASSUMPTION_LABEL },
      { key: "repeat_reduction_pct", name: "Repeat stops reduced by", value: repPct, unit: "percent", label: ASSUMPTION_LABEL },
    ],
    formulas, notes: [...NOTES],
    sources: costSource.source_id in SOURCES ? [SOURCES[costSource.source_id]] : [],
    calculator_version: CALCULATOR_VERSION,
  };
}

const round1 = (v: number) => Math.round(v * 10) / 10;

/** The line's own starting numbers from its unplanned stops (the KPI loss Pareto by reason) over the window:
 *  stops per month = stops x 30 / days; minutes to fix = downtime minutes / stops; a stop is a repeat when its reason
 *  already stopped the line earlier in the window. Null when the line has no downtime events yet. */
export function baselineFromLine(kpis: LineKpis, costPerHour: number | null, costSource: string): RoiBaseline | null {
  const rows = kpis.pareto_reason ?? [];
  const events = rows.reduce((a, r) => a + (r.events > 0 ? r.events : 0), 0);
  const downtime = rows.reduce((a, r) => a + (r.minutes > 0 ? r.minutes : 0), 0);
  const days = kpis.window?.days ?? 0;
  if (events <= 0 || days <= 0) return null;
  const repeats = rows.reduce((a, r) => a + Math.max(r.events - 1, 0), 0);
  return {
    line_id: kpis.line.id, line_name: kpis.line.name, days, events, downtime_minutes: round1(downtime),
    stops_per_month: round1((events * 30) / days), minutes_to_fix: round1(downtime / events),
    repeat_share_pct: round1((repeats / events) * 100), cost_per_hour: costPerHour, cost_source: costSource,
    basis: `${events} unplanned stop${events === 1 ? "" : "s"} and ${round1(downtime)} minutes of downtime on ${kpis.line.name} in the last ${days} days.`,
  };
}

/** Calculator inputs from a baseline: the line's cost per hour as the plant's own figure. */
export function inputsFromBaseline(b: RoiBaseline | null, base: RoiInputs = DEFAULT_INPUTS): RoiInputs {
  if (!b) return { ...base };
  return {
    ...base, stops_per_month: b.stops_per_month, minutes_to_fix: b.minutes_to_fix, repeat_share_pct: b.repeat_share_pct,
    industry: b.cost_per_hour != null ? "custom" : base.industry, cost_per_hour: b.cost_per_hour, lines: 1,
  };
}

/** A form field's text to a number; empty is null (the industry default for cost, invalid elsewhere). */
export function parseNumber(raw: string): number | null {
  const t = raw.trim();
  if (t === "") return null;
  const v = Number(t);
  return Number.isFinite(v) ? v : Number.NaN;
}
