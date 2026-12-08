/** Pure helpers for the proposals page and the "Top opportunity" tile (unit-tested, no React).
 *  Nothing here computes money: every number comes from rules.payback through the API. These only format
 *  it, group cards and turn the inputs form into the calculator's inputs. */
import type { Category, Horizon, PaybackInputs, Proposal, ProposalStatus, Range } from "./types";

export const CATEGORY_LABEL: Record<Category, string> = {
  fix: "Fix", spare: "Spare", pm_change: "PM change", poka_yoke: "Poka-yoke",
  retrofit: "Retrofit", automation: "Automation", redesign: "Redesign",
};
export const HORIZON_LABEL: Record<Horizon, string> = { short: "Short term", long: "Long term" };
export const STATUS_LABEL: Record<ProposalStatus, string> = {
  draft: "Draft", accepted: "Accepted", rejected: "Rejected", done: "Done",
};

export function formatNumber(n: number | null | undefined, digits = 0): string {
  if (n == null) return "—";
  return n.toLocaleString("en-US", { minimumFractionDigits: 0, maximumFractionDigits: digits });
}

/** "1,800 – 2,600", or one number when low == high. Money is in the plant's own currency (no symbol). */
export function formatRange(r: Range | null | undefined, digits = 0, unit = ""): string {
  if (!r || (r.low == null && r.high == null)) return "—";
  const lo = formatNumber(r.low, digits);
  const hi = formatNumber(r.high, digits);
  const s = r.low === r.high ? lo : `${lo} – ${hi}`;
  return unit ? `${s} ${unit}` : s;
}

export function formatPercentRange(r: Range | null | undefined): string {
  if (!r || r.low == null || r.high == null) return "—";
  const lo = Math.round(r.low * 100);
  const hi = Math.round(r.high * 100);
  return lo === hi ? `${lo}%` : `${lo} – ${hi}%`;
}

/** Simple payback in plain words. low = best case, high = worst case (null: does not pay back there). */
export function paybackText(r: Range | null | undefined): string {
  if (!r) return "Enter the costs to estimate";
  if (r.low == null) return "Does not pay back";
  if (r.high == null) return `${formatNumber(r.low, 1)} months at best; may not pay back`;
  if (r.low === r.high) return `${formatNumber(r.low, 1)} months`;
  return `${formatNumber(r.low, 1)} – ${formatNumber(r.high, 1)} months`;
}

export interface LossGroup { key: string; label: string; machineName: string | null; machineHref: string | null;
  minutesPerWeek: number; events: number; windowDays: number; items: Proposal[] }

/** Cards grouped by the loss they attack: biggest loss first; short-term options before long-term ones. */
/** Catalog numbers of the parts a proposal cites ("part:<catalog>" sources), in order, once each. */
export function partCatalogs(p: Pick<Proposal, "sources">): string[] {
  return [...new Set(p.sources.filter((s) => s.kind === "part" && s.id.startsWith("part:")).map((s) => s.id.slice(5)).filter(Boolean))];
}

/** `?loss=` matches a loss group by its key ("<machine>|<reason>") or by the reason code alone. */
export function matchesLoss(groupKey: string, loss: string | null | undefined): boolean {
  if (!loss) return false;
  const want = loss.trim().toUpperCase();
  return groupKey.toUpperCase() === want || (groupKey.split("|")[1] ?? "").toUpperCase() === want;
}

export function groupByLoss(items: Proposal[]): LossGroup[] {
  const groups = new Map<string, LossGroup>();
  for (const p of items) {
    const g = groups.get(p.loss.key) ?? {
      key: p.loss.key, label: p.loss.label, machineName: p.loss.machine_name, machineHref: p.loss.machine_href,
      minutesPerWeek: p.loss.minutes_per_week, events: p.loss.events, windowDays: p.loss.window_days, items: [],
    };
    g.items.push(p);
    groups.set(p.loss.key, g);
  }
  const order = (p: Proposal) => (p.horizon === "short" ? 0 : 1);
  return [...groups.values()]
    .map((g) => ({ ...g, items: [...g.items].sort((a, b) => order(a) - order(b) || a.created_at.localeCompare(b.created_at)) }))
    .sort((a, b) => b.minutesPerWeek - a.minutesPerWeek || a.key.localeCompare(b.key));
}

export interface StatusAction { to: ProposalStatus; label: string; variant: "primary" | "secondary" | "ghost"; needsReason?: boolean }

/** What a person may do next (mirrors the store's transitions). */
export function statusActions(status: ProposalStatus): StatusAction[] {
  switch (status) {
    case "draft": return [{ to: "accepted", label: "Accept", variant: "primary" }, { to: "rejected", label: "Reject", variant: "ghost", needsReason: true }];
    case "accepted": return [{ to: "done", label: "Mark done", variant: "secondary" }, { to: "rejected", label: "Reject", variant: "ghost", needsReason: true }, { to: "draft", label: "Back to draft", variant: "ghost" }];
    case "rejected": return [{ to: "draft", label: "Reopen", variant: "ghost" }];
    default: return [];
  }
}

export function counts(items: Proposal[]): Record<ProposalStatus, number> {
  const c: Record<ProposalStatus, number> = { draft: 0, accepted: 0, rejected: 0, done: 0 };
  for (const p of items) c[p.status] += 1;
  return c;
}

/** The open proposal with the best worst-case 3-year net (same order as GET /proposals/top). */
export function topOpportunity(items: Proposal[]): Proposal | null {
  const open = items.filter((p) => p.status === "draft" || p.status === "accepted");
  const net = (p: Proposal) => p.payback.net_3yr?.low ?? null;
  return [...open].sort((a, b) => {
    const x = net(a), y = net(b);
    if (x == null && y == null) return a.id.localeCompare(b.id);
    if (x == null) return 1;
    if (y == null) return -1;
    return y - x || a.id.localeCompare(b.id);
  })[0] ?? null;
}

/* ---------- inputs form ---------- */

export interface InputsForm {
  partsLow: string; partsHigh: string;
  labourLow: string; labourHigh: string; labourRate: string;
  downtimeLow: string; downtimeHigh: string;
  reductionLow: string; reductionHigh: string;          // percent
  valueMethod: "margin" | "flat" | "none"; margin: string; units: string; rate: string; valueNote: string;
  freedLow: string; freedHigh: string;
  recurringLow: string; recurringHigh: string;
  weeks: string;
}

const s = (n: number | null | undefined) => (n == null ? "" : String(n));

export function toForm(i: PaybackInputs): InputsForm {
  const v = i.value;
  return {
    partsLow: s(i.parts_cost?.low), partsHigh: s(i.parts_cost?.high),
    labourLow: s(i.labour_hours?.low), labourHigh: s(i.labour_hours?.high), labourRate: s(i.labour_rate_per_hour ?? 0),
    downtimeLow: s(i.install_downtime_minutes?.low), downtimeHigh: s(i.install_downtime_minutes?.high),
    reductionLow: s(i.expected_reduction.low == null ? null : Math.round(i.expected_reduction.low * 1000) / 10),
    reductionHigh: s(i.expected_reduction.high == null ? null : Math.round(i.expected_reduction.high * 1000) / 10),
    valueMethod: v ? v.method : "none", margin: s(v?.margin_per_unit), units: s(v?.units_per_minute),
    rate: s(v?.rate_per_minute), valueNote: v?.note ?? "",
    freedLow: s(i.labour_hours_freed_per_week?.low ?? 0), freedHigh: s(i.labour_hours_freed_per_week?.high ?? 0),
    recurringLow: s(i.recurring_cost_per_year?.low ?? 0), recurringHigh: s(i.recurring_cost_per_year?.high ?? 0),
    weeks: s(i.weeks_per_year ?? 50),
  };
}

function num(v: string, label: string): number | null {
  const t = v.trim().replace(/,/g, "");
  if (t === "") return null;
  const n = Number(t);
  if (!Number.isFinite(n)) throw new Error(`${label} must be a number`);
  if (n < 0) throw new Error(`${label} cannot be negative`);
  return n;
}

/** Low/high pair: both empty -> null; one empty -> the other (a point estimate); low above high -> error. */
function pair(lo: string, hi: string, label: string): Range | null {
  const a = num(lo, label), b = num(hi, label);
  if (a == null && b == null) return null;
  const low = a ?? b!, high = b ?? a!;
  if (low > high) throw new Error(`${label}: low is above high`);
  return { low, high };
}

/** Form -> calculator inputs, keeping what the form does not edit (loss minutes, horizon). Throws with a
 *  plain message on bad input; the API validates again and rules.payback is the only thing that computes. */
export function fromForm(f: InputsForm, base: PaybackInputs): PaybackInputs {
  const red = pair(f.reductionLow, f.reductionHigh, "Expected reduction");
  if (!red) throw new Error("Expected reduction is required");
  if ((red.high ?? 0) > 100) throw new Error("Expected reduction cannot be above 100%");
  let value: PaybackInputs["value"] = null;
  if (f.valueMethod === "margin") {
    const margin = num(f.margin, "Margin per unit"), units = num(f.units, "Units per minute");
    if (margin == null || units == null) throw new Error("Give the margin per unit and the units per minute");
    value = { method: "margin", margin_per_unit: margin, units_per_minute: units, rate_per_minute: null, note: f.valueNote.trim() || null };
  } else if (f.valueMethod === "flat") {
    const rate = num(f.rate, "Value per minute");
    if (rate == null) throw new Error("Give the value per minute");
    value = { method: "flat", margin_per_unit: null, units_per_minute: null, rate_per_minute: rate, note: f.valueNote.trim() || null };
  }
  const weeks = num(f.weeks, "Weeks per year") ?? 50;
  return {
    ...base,
    parts_cost: pair(f.partsLow, f.partsHigh, "Parts cost"),
    labour_hours: pair(f.labourLow, f.labourHigh, "Labour hours"),
    labour_rate_per_hour: num(f.labourRate, "Labour rate") ?? 0,
    install_downtime_minutes: pair(f.downtimeLow, f.downtimeHigh, "Install downtime"),
    expected_reduction: { low: (red.low ?? 0) / 100, high: (red.high ?? 0) / 100 },
    value,
    labour_hours_freed_per_week: pair(f.freedLow, f.freedHigh, "Labour hours freed") ?? { low: 0, high: 0 },
    recurring_cost_per_year: pair(f.recurringLow, f.recurringHigh, "Recurring cost") ?? { low: 0, high: 0 },
    weeks_per_year: weeks,
  };
}

/** Rows of the payback table, in reading order. */
export function paybackRows(p: Proposal["payback"]): { label: string; value: string; formula?: string }[] {
  return [
    { label: "Value per minute", value: formatNumber(p.value_per_minute, 2), formula: p.formula.value_per_minute },
    { label: "One-time cost", value: formatRange(p.one_time_cost), formula: p.formula.one_time_cost },
    { label: "Recovered per week", value: formatRange(p.recovered_minutes_per_week, 1, "min"), formula: p.formula.recovered_minutes_per_week },
    { label: "Labour hours freed per year", value: formatRange(p.labour_hours_freed_per_year, 1, "h") },
    { label: "Weekly benefit", value: formatRange(p.weekly_benefit), formula: p.formula.weekly_benefit },
    { label: "Annual benefit", value: formatRange(p.annual_benefit), formula: p.formula.annual_benefit },
    { label: "Simple payback", value: paybackText(p.payback_months), formula: p.formula.payback_months },
    { label: `Net over ${p.inputs.horizon_years ?? 3} years`, value: formatRange(p.net_3yr), formula: p.formula.net_3yr },
  ];
}
