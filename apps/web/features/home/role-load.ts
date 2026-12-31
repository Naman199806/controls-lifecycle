/**
 * Data for the role homes (brief 173), from the APIs the app already calls. Each source is best effort (a failing one
 * leaves its card empty, never a blank page). Bounded: 40 lines, 10 plants.
 */
import { listIncidents, openActionItems } from "@/features/incidents/api";
import { loadAllLines } from "@/features/personas/all-lines";
import { listLivePilots } from "@/features/pilot-week/api";
import { listProposals } from "@/features/proposals/api";
import { getRecommendations, listSparePlants } from "@/features/spares/api";
import { lineKpis, MAX_LINES } from "./load";
import {
  lineOwnerCards, maintenanceCards, managerCards, weekVsBaseline,
  type LineWeek, type OwnerInput, type RoleCard, type SpareLite, type StopLite,
} from "./role-home";
import { topImprovement } from "./story";
import type { Role } from "../roles/logic";

const soft = <T,>(p: Promise<T>): Promise<T | null> => p.catch(() => null);

const lite = (i: Awaited<ReturnType<typeof listIncidents>>["items"][number]): StopLite => ({
  id: i.id, title: i.title, href: i.href, owner_id: i.owner_id, machine_id: i.machine_id, fault_code: i.fault_code,
  machine_name: i.machine_name, status: i.status,
});

async function manager(seesPilots: boolean): Promise<RoleCard[]> {
  const [lines, pilots] = await Promise.all([loadAllLines(), seesPilots ? soft(listLivePilots()) : null]);
  const weeks: LineWeek[] = await Promise.all(lines.slice(0, MAX_LINES).map(async (l) => {
    const [month, week] = await Promise.all([lineKpis(l.id, l.name, 30), lineKpis(l.id, l.name, 7)]);
    const trend = month?.trend ?? [];
    const hasData = (month?.data?.runs ?? 0) + (month?.data?.events ?? 0) > 0 || trend.some((d) => (d.inputs?.planned_production_minutes ?? 0) > 0);
    return { lineId: l.id, lineName: l.name, hasData, ...weekVsBaseline(trend, week?.downtime, month?.downtime) };
  }));
  const worst = (pilots ?? []).sort((a, b) => ({ red: 0, amber: 1, green: 2 })[a.status] - ({ red: 0, amber: 1, green: 2 })[b.status])[0] ?? null;
  return managerCards(weeks, seesPilots ? worst : undefined);
}

async function maintenance(): Promise<RoleCard[]> {
  const [page, actions, plants] = await Promise.all([
    soft(listIncidents({ status: ["open", "monitoring", "resolved", "closed"] })), soft(openActionItems()), soft(listSparePlants()),
  ]);
  const recs = await Promise.all((plants ?? []).slice(0, 10).map((p) => soft(getRecommendations(p.id))));
  const spares: SpareLite[] = recs.flatMap((r) => r?.items ?? []);
  const orders = (actions ?? []).filter((a) => a.work_order_id != null);
  return maintenanceCards((page?.items ?? []).map(lite), orders, spares);
}

async function lineOwner(lineId: string | null): Promise<RoleCard[]> {
  const lines = await loadAllLines();
  const line = lines.find((l) => l.id === lineId) ?? lines[0];
  if (!line) return lineOwnerCards(null);
  const [month, page, proposals] = await Promise.all([
    lineKpis(line.id, line.name, 30), soft(listIncidents({ status: ["open", "monitoring"] })), soft(listProposals(line.id)),
  ]);
  const week = await lineKpis(line.id, line.name, 7);
  const trend = month?.trend ?? [];
  const top = week?.top_losses?.[0] ?? week?.pareto_reason?.[0] ?? null;
  const input: OwnerInput = {
    lineId: line.id, lineName: line.name,
    hasData: (month?.data?.runs ?? 0) + (month?.data?.events ?? 0) > 0 || trend.some((d) => (d.inputs?.planned_production_minutes ?? 0) > 0),
    todayMinutes: trend.length ? trend[trend.length - 1].inputs?.unplanned_downtime_minutes ?? 0 : 0,
    weekMinutes: weekVsBaseline(trend, week?.downtime, month?.downtime).weekMinutes,
    topLoss: top ? { label: top.reason_text ?? top.label, minutes: Math.round(top.minutes) } : null,
    nextStep: proposals ? topImprovement(proposals.items) : null,
    openStops: (page?.items ?? []).filter((i) => i.line_id === line.id).map(lite),
  };
  return lineOwnerCards(input);
}

export function loadRoleCards(role: Role, homeLineId: string | null, seesPilots = true): Promise<RoleCard[]> {
  return role === "manager" ? manager(seesPilots) : role === "maintenance" ? maintenance() : lineOwner(homeLineId);
}
