/**
 * Offline (mock) sample KPIs for the plant scorecard (brief 104): 30 synthetic days for the demo lines that have no
 * generated KPI file (Filler line 1 uses features/kpis/demo-data). Deterministic, labelled "Sample data" on screen,
 * never plant records. Packaging line 2 has an abnormal day today so the banner shows in the demo.
 */
import { DEMO_LINE_KPIS } from "../kpis/demo-data";
import { emptyLineKpis } from "../kpis/logic";
import type { KpiLoss, KpiOee, LineKpis } from "../kpis/types";

interface Spec { machineId: string; machineName: string; reason: string; base: number; today: number; oee: number }

const SPECS: Record<string, Spec> = {
  "line-a2": { machineId: "mach-wrap", machineName: "Case wrapper", reason: "Film break at the wrapper", base: 45, today: 165, oee: 0.71 },
  "line-a3": { machineId: "mach-cnc", machineName: "CNC mill 1", reason: "Tool change overrun", base: 30, today: 35, oee: 0.66 },
  "line-a4": { machineId: "mach-air", machineName: "Main air compressor", reason: "Low air pressure trip", base: 12, today: 9, oee: 0.93 },
};

const END = DEMO_LINE_KPIS.window.end;
const DAY = 86_400_000;

function day(i: number, minutes: number, oee: number): KpiOee {
  const t = DEMO_LINE_KPIS.trend[0];
  const key = new Date(Date.parse(END) - (30 - i) * DAY).toISOString().slice(0, 10);
  return { ...t, key, label: key, oee, availability: Math.min(1, oee + 0.08), inputs: { ...t.inputs, unplanned_downtime_minutes: minutes, planned_production_minutes: 1410 } };
}

export function demoLineKpis(lineId: string, lineName: string, days: number): LineKpis | null {
  const s = SPECS[lineId];
  if (!s) return null;
  // A fixed wobble (no randomness) so the trend is not flat.
  const trend = Array.from({ length: 31 }, (_, i) => {
    const wobble = ((i * 7) % 5) - 2;
    return i === 30 ? day(i, s.today, s.oee - (s.today > 2 * s.base ? 0.12 : 0)) : day(i, s.base + wobble * 3, s.oee + wobble / 100);
  }).slice(-Math.max(1, Math.min(31, days + 1)));
  const minutes = trend.slice(-7).reduce((n, d) => n + d.inputs.unplanned_downtime_minutes, 0);
  const loss: KpiLoss = {
    key: `${s.machineId}|R`, label: s.reason, machine_id: s.machineId, machine_name: s.machineName,
    machine_href: `/machines/${s.machineId}`, reason_code: "R", reason_text: s.reason, minutes, events: 7, share: 1, cumulative_share: 1,
  };
  const base = emptyLineKpis(lineId, lineName, END, days);
  return {
    ...base, trend, current: trend[trend.length - 1],
    pareto_reason: [{ ...loss, key: "R", machine_id: null, machine_name: null, machine_href: null }],
    pareto_machine: [{ ...loss, key: s.machineId, label: s.machineName }], top_losses: [loss],
    data: { runs: trend.length, events: 7 * trend.length }, source: "Sample data (offline demo)",
  };
}
