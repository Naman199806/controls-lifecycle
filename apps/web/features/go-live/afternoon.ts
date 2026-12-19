/** Install in an afternoon (brief 277): six go-live items that turn green from real signals, never from a tick.
 *  Facts come from the plant's own records (GoLiveFacts) and the line's pilot-ready record. Pure and unit-tested; no AI decides anything. */
import type { GoLiveFacts, ItemStatus } from "./checklist-types";

/** The parts of a line's pilot-ready record this checklist reads. */
export interface LineSignals {
  /** Date of the first stop stored for the line; null before one exists. */
  first_stop: string | null;
  /** Date the before-pilot baseline was locked; null while it is open. */
  baseline_locked_on: string | null;
}

export type AfternoonKey = "plant" | "lines" | "people" | "connection" | "first_stop" | "baseline";
export interface AfternoonItem {
  key: AfternoonKey; title: string; status: ItemStatus; evidence: string; missing: string | null;
  action: { label: string; href: string }; simulated: boolean;
}
export interface Afternoon { items: AfternoonItem[]; done: number; total: number; next: AfternoonItem | null }

const pl = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const st = (done: boolean, partial: boolean): ItemStatus => (done ? "done" : partial ? "partial" : "todo");

export function buildAfternoon(f: GoLiveFacts, line: LineSignals | null): Afternoon {
  const L = f.line_id ? `/lines/${encodeURIComponent(f.line_id)}` : "/lines";
  const sim = f.data_simulated;
  const live = f.connections_mapped > 0 && f.signals_mapped > 0 && f.signals_live > 0;
  const mk = (i: Omit<AfternoonItem, "missing"> & { missing: string }): AfternoonItem => ({ ...i, missing: i.status === "done" ? null : i.missing });
  const items: AfternoonItem[] = [
    mk({ key: "plant", title: "Plant created", status: st(!!f.plant_name.trim(), false), evidence: f.plant_name.trim() || "None yet",
      missing: "No plant yet. Everything else hangs off it.", action: { label: "Create the plant", href: "/plants" }, simulated: false }),
    mk({ key: "lines", title: "Lines and machines imported", status: st(f.lines_set_up >= 1, f.lines_total > 0),
      evidence: `${f.lines_set_up} of ${pl(f.lines_total, "line")} with stations and machines`,
      missing: f.lines_total > 0 ? "A line exists but has no stations or machines yet. Import your asset list." : "No line yet. Import your line and machine list.",
      action: { label: "Import the asset list", href: "/go-live/pilot-ready#import-mapping" }, simulated: false }),
    mk({ key: "people", title: "People invited", status: st(f.people_invited >= 2, f.people_invited > 0), evidence: `${pl(f.people_invited, "person", "people")} invited`,
      missing: "Invite at least two people besides yourself: import a CSV or an Entra export, then send the invites.",
      action: { label: "Import and invite people", href: "/go-live/pilot-ready#import-mapping" }, simulated: false }),
    mk({ key: "connection", title: "Connection healthy", status: st(live, f.connections_mapped > 0 || f.signals_mapped > 0),
      evidence: `${pl(f.connections_mapped, "connection")}, ${f.signals_live} of ${pl(f.signals_mapped, "signal")} sending live values`,
      missing: f.connections_mapped === 0 ? "Nothing connected yet. Install the collector or connect read-only with plant IT."
        : f.signals_mapped === 0 ? "Connected, but no signal is mapped to a machine." : "Mapped, but no signal has sent a value yet. Run the collector doctor.",
      action: { label: f.connections_mapped === 0 ? "Install the collector" : "Open data connections", href: f.line_id ? `${L}/data` : "/lines" }, simulated: sim && live }),
    mk({ key: "first_stop", title: "First stop seen", status: st(!!line?.first_stop, false),
      evidence: line?.first_stop ? `First stop on ${line.first_stop}` : "None yet",
      missing: f.line_id ? "No stop stored for the line yet. It appears with the first stop in the readings, or import a stop history." : "Add a line first.",
      action: { label: "Open live data", href: f.line_id ? `${L}/live` : "/lines" }, simulated: sim && !!line?.first_stop }),
    mk({ key: "baseline", title: "Baseline window chosen", status: st(!!line?.baseline_locked_on, false),
      evidence: line?.baseline_locked_on ? `Locked on ${line.baseline_locked_on}` : "Not locked",
      missing: line?.first_stop ? "Lock the before-pilot baseline so the case study compares against it." : "Needs stops first: the baseline locks the counts at that moment.",
      action: { label: "Choose the baseline", href: "/go-live/pilot-ready" }, simulated: false }),
  ];
  const done = items.filter((i) => i.status === "done").length;
  return { items, done, total: items.length, next: items.find((i) => i.status !== "done") ?? null };
}
