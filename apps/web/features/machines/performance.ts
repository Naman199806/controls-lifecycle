/**
 * Machine › Performance (brief 104): the line KPI report (rules.kpi on the API) narrowed to one machine. No new
 * calculation: the machine's OEE row, its MTBF/MTTR row and its downtime reasons are picked from the line report;
 * only the reason shares are re-based on this machine's own stop minutes. Pure: unit-tested.
 */
import type { KpiLoss, KpiOee, KpiReliability, LineKpis } from "../kpis/types";

export interface MachinePerformance {
  oee: KpiOee | null;
  reliability: KpiReliability | null;
  reasons: KpiLoss[];
  downtimeMinutes: number;
  /** Share of the line's unplanned stop minutes caused by this machine (0..1), null when the line has none. */
  lineShare: number | null;
}

export function machinePerformance(data: LineKpis, machineId: string, machineName?: string | null): MachinePerformance {
  const oee = data.by_machine.find((r) => r.key === machineId || (machineName != null && r.label === machineName)) ?? null;
  const reliability = data.reliability.find((r) => r.machine_id === machineId) ?? null;
  // Top losses are per machine and reason; the reason Pareto is line-wide (machine_id null) unless the API split it.
  const fromTop = data.top_losses.filter((l) => l.machine_id === machineId);
  const base = fromTop.length ? fromTop : data.pareto_reason.filter((l) => l.machine_id === machineId);
  const total = base.reduce((n, l) => n + l.minutes, 0);
  let cum = 0;
  const reasons = [...base].sort((a, b) => b.minutes - a.minutes).map((l) => {
    const share = total > 0 ? l.minutes / total : 0;
    cum += share;
    return { ...l, share, cumulative_share: Math.min(1, cum) };
  });
  const lineTotal = data.pareto_machine.reduce((n, l) => n + l.minutes, 0);
  const machineTotal = data.pareto_machine.find((l) => l.machine_id === machineId)?.minutes ?? total;
  return {
    oee, reliability, reasons, downtimeMinutes: machineTotal,
    lineShare: lineTotal > 0 ? machineTotal / lineTotal : null,
  };
}
