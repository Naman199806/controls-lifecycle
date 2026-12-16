/** The goal (225) and last four weeks (224) of one owner's KPI, picked out of the server's answers. Pure. */
export interface GoalLike { kpi_key: string | null; owner_id: string; target: number; status: string; due: string }
export interface WeekLike { period_start: string; value: number | null }

export function goalFor(goals: GoalLike[], kpi: string, ownerId: string): number | null {
  const mine = goals.filter((g) => g.kpi_key === kpi && g.owner_id === ownerId && g.status !== "proposed")
    .sort((a, b) => b.due.localeCompare(a.due));
  return mine[0]?.target ?? null;
}

export function lastWeeks(series: WeekLike[], weeks = 4): (number | null)[] {
  return [...series].sort((a, b) => a.period_start.localeCompare(b.period_start)).slice(-weeks).map((w) => w.value);
}
