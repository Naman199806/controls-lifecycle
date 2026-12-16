"use client";
/** Goal and 4-week trend for a card, read from 224 and 225. Optional context: a failure shows the number without it. */
import { listGoals } from "@/features/goals/api";
import { kpiLibrary } from "@/features/kpi-library/api";
import { useLoad } from "@/features/plants/use-load";
import { goalFor, lastWeeks } from "./context";

export function useMetricContext(kpi: string, ownerId: string | undefined, on: boolean): { goal: number | null; trend: (number | null)[] } {
  const got = useLoad(async () => {
    if (!on || !ownerId) return null;
    const [detail, goals] = await Promise.all([
      kpiLibrary.detail(kpi, ownerId).catch(() => null),
      listGoals("").catch(() => null),
    ]);
    return {
      goal: goals ? goalFor(goals.goals, kpi, ownerId) : null,
      trend: detail && detail.selected_owner_id === ownerId ? lastWeeks(detail.trend) : [],
    };
  }, [kpi, ownerId ?? "", on]);
  return got.data ?? { goal: null, trend: [] };
}
