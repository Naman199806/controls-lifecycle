"use client";
/** Loads what the explanation needs when its popover opens: the library's definition, inputs and 8 weeks (224), the
 *  line's stop minutes (for what moved it) and the data health (214). Each part is optional: a part that fails leaves
 *  that section out and the number still explains itself. */
import { getDataQuality } from "@/features/data-quality/api";
import { kpiLibrary } from "@/features/kpi-library/api";
import { getLineKpis } from "@/features/kpis/api";
import { useLoad } from "@/features/plants/use-load";
import { contributions, freshnessText, inputsFromTotals, lastNWeeks, latestSeen, parseInputs, type Contributions, type Input } from "./explain";
import type { MetricOwner } from "./reading";

/** KPIs whose movement is stop minutes, so "what moved it" is the biggest losses by minutes. */
export const LOSS_KPIS = new Set(["downtime_minutes", "availability", "oee", "stops", "repeat_stops"]);

export interface Loaded {
  inputs: Input[]; trend: (number | null)[]; contributions: Contributions | null; contributionsBy: string;
  freshness: string | null; trust: string | null; ready: boolean;
}
const EMPTY: Loaded = { inputs: [], trend: [], contributions: null, contributionsBy: "", freshness: null, trust: null, ready: false };

export function useExplanation(kpi: string, owner: MetricOwner | undefined): Loaded {
  const got = useLoad(async (): Promise<Loaded> => {
    if (!owner) return { ...EMPTY, ready: true };
    const [detail, line, health] = await Promise.all([
      kpiLibrary.detail(kpi, owner.id).catch(() => null),
      getLineKpis(owner.id, owner.name, 7).catch(() => null),
      getDataQuality(owner.id, owner.name).catch(() => null),
    ]);
    const mine = detail && detail.selected_owner_id === owner.id ? detail.trend : [];
    const newest = [...mine].sort((a, b) => a.period_start.localeCompare(b.period_start)).pop();
    const fromLibrary = parseInputs(newest?.inputs);
    const totals = line?.current?.inputs as unknown as Record<string, number> | undefined;
    const losses = line && LOSS_KPIS.has(kpi) ? line.top_losses : [];
    const trust = health?.kpis?.[kpi === "quality_rate" ? "quality" : kpi];
    return {
      inputs: fromLibrary.length ? fromLibrary : inputsFromTotals(kpi, totals),
      trend: lastNWeeks(mine),
      contributions: contributions(losses.map((l) => ({ label: l.machine_name && !l.label.startsWith(l.machine_name) ? `${l.machine_name}: ${l.label}` : l.label, minutes: l.minutes }))),
      contributionsBy: "stops by minutes, last 7 days",
      freshness: health?.monitored ? freshnessText(latestSeen(health.signals.map((s) => s.last_seen)), Date.now()) : null,
      trust: trust ? trust.label : null,
      ready: true,
    };
  }, [kpi, owner?.id ?? ""]);
  return got.data ?? EMPTY;
}
