/** Loads the other things a shift handover mentions (work orders, PMs, round findings, changeovers, alerts) from the
 *  features that already own them, and reduces each to a plain row for the draft builder (./handover-draft). Read-only.
 *  One source failing never stops the draft: it is listed in `failed` and the editor says so. */
import { listAlerts } from "@/features/alerts/api";
import { changeovers } from "@/features/changeovers/api";
import { getLine } from "@/features/plants/api";
import { getLinePm, listTasks } from "@/features/pm/api";
import { getCompliance } from "@/features/rounds/api";
import { listMachineWorkOrders } from "@/features/work-orders/api";
import { NO_SOURCES, type PmRow, type ShiftSources, type SourceRow } from "./handover-draft";
import type { ShiftReport } from "./types";

const MAX_MACHINES = 20;   // work orders are fetched per machine; a line has fewer than this
const within = (iso: string | null | undefined, from: number, to: number) => { const t = iso ? Date.parse(iso) : NaN; return t >= from && t < to; };

export async function loadShiftSources(report: ShiftReport): Promise<ShiftSources> {
  const lineId = report.line.id, from = Date.parse(report.start_at), to = Date.parse(report.end_at);
  const failed: string[] = [];
  const guard = async <T,>(name: string, fn: () => Promise<T>, empty: T): Promise<T> => {
    try { return await fn(); } catch { failed.push(name); return empty; }
  };

  const [workOrders, pms, rounds, changeoverRows, alerts] = await Promise.all([
    guard<SourceRow[]>("work orders", async () => {
      const machines = (await getLinePm(lineId)).machines.slice(0, MAX_MACHINES);
      const lists = await Promise.all(machines.map(async (m) => (await listMachineWorkOrders(m.machine_id)).map((w) => ({ w, name: m.machine_name }))));
      return lists.flat().filter(({ w }) => !w.closed_at && Date.parse(w.opened_at) < to)
        .sort((a, b) => Date.parse(a.w.opened_at) - Date.parse(b.w.opened_at) || a.w.id.localeCompare(b.w.id))
        .map(({ w, name }) => ({ id: w.id, text: `Work order ${w.external_id} open on ${name}${w.description ? `: ${w.description}` : ""}`, href: `/machines/${w.machine_id ?? ""}` }));
    }, []),
    guard<PmRow[]>("PMs", async () => (await listTasks(lineId)).filter((t) => t.status === "active").map((t) => ({
      id: t.id, title: t.title, machine: t.machine_name, intervalDays: t.interval_days, lastDoneAt: t.last_done_at, href: `/machines/${t.machine_id}` })), []),
    guard<SourceRow[]>("round findings", async () => {
      const plantId = (await getLine(lineId)).plant_id;
      return (await getCompliance(plantId, lineId, 2)).trends.filter((t) => within(t.last_at, from, to))
        .map((t) => ({ id: `${t.section_id}:${t.checkpoint_id}`, text: `Round finding: ${t.machine_name}, ${t.label}: ${t.last_answer}`,
          href: t.ticket_id ? `/tickets/${t.ticket_id}` : null }));
    }, []),
    guard<SourceRow[]>("changeovers", async () => (await changeovers.overview(lineId)).log.filter((c) => within(c.start, from, to))
      .map((c) => ({ id: c.key, text: `Changeover ${c.from_product} to ${c.to_product}${c.minutes != null ? `, ${c.minutes} min` : ", not finished"}`, href: `/lines/${lineId}/changeovers` })), []),
    guard<SourceRow[]>("alerts", async () => (await listAlerts("unread")).items.filter((a) => Date.parse(a.created_at) < to)
      .map((a) => ({ id: a.id, text: `Alert still open: ${a.title}`, href: "/alerts" })), []),
  ]);
  return { ...NO_SOURCES, workOrders, pms, rounds, changeovers: changeoverRows, alerts, failed };
}
