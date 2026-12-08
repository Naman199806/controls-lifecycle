/**
 * Data for the plant scorecard (brief 104), from the existing list and KPI APIs; each line is loaded on its own and
 * best effort (a failing source leaves a gap on that card, never blanks the page). Bounded: 40 lines.
 */
import { listIncidents } from "@/features/incidents/api";
import { getLineKpis } from "@/features/kpis/api";
import { listMachines } from "@/features/plants/api";
import { getShiftOverview } from "@/features/shift/api";
import { loadAllLines } from "@/features/personas/all-lines";
import { API_CONFIGURED } from "@/lib/api";
import type { LineKpis } from "@/features/kpis/types";
import { demoLineKpis } from "./demo";
import { lineCard, sortCards, type LineCard } from "./scorecard";

export const MAX_LINES = 40;

const soft = <T,>(p: Promise<T>): Promise<T | null> => p.catch(() => null);

/** KPIs for a line; offline, lines without the generated demo file get the synthetic sample. */
export async function lineKpis(lineId: string, lineName: string, days: number): Promise<LineKpis | null> {
  const got = await soft(getLineKpis(lineId, lineName, days));
  if (!API_CONFIGURED && (!got || got.trend.length === 0)) return demoLineKpis(lineId, lineName, days) ?? got;
  return got;
}

export async function loadScorecard(): Promise<LineCard[]> {
  const [lines, incidents] = await Promise.all([loadAllLines(), soft(listIncidents({ status: ["open", "monitoring"] }))]);
  const open = incidents?.items ?? [];
  const cards = await Promise.all(lines.slice(0, MAX_LINES).map(async (l) => {
    const [month, week, machines, shift] = await Promise.all([
      lineKpis(l.id, l.name, 30), lineKpis(l.id, l.name, 7), soft(listMachines(l.id)), soft(getShiftOverview(l.id, l.name)),
    ]);
    const ids = new Set((machines ?? []).map((m) => m.id));
    return lineCard({
      lineId: l.id, lineName: l.name, plantName: l.plant, month, week,
      rates: Object.fromEntries((machines ?? []).map((m) => [m.id, m.downtime_cost_per_hour])),
      incidents: open.filter((i) => i.line_id === l.id || (i.machine_id != null && ids.has(i.machine_id))),
      shift: shift ? shift.current?.name ?? "Between shifts" : null,
    });
  }));
  return sortCards(cards);
}
