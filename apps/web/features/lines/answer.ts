/**
 * The answer first (brief 143): the sentences at the top of the line Overview. Formatting only: every number
 * comes from the server's fixed rule (brief 141 `/focus/home`, the plant's own CMMS history). Pure: unit-tested.
 */
import type { FocusNumber } from "../focus/types";
import { formatMetric } from "../metric-source/format";

const whole = (v: number) => Math.round(v).toLocaleString("en-US");

export type AnswerTone = "good" | "bad" | "neutral";

/** "62 minutes lost to stops this week, down from 95 in the baseline week." */
export function lineAnswer(numbers: FocusNumber[], stopsThisWeek: number, windows: { week: string; baseline: string } | null = null,
  sources: { week?: string | null; baseline?: string | null } = {}): { text: string; tone: AnswerTone } {
  const d = numbers.find((x) => x.key === "downtime_minutes");
  const words: Record<string, string> = { stop_log: "the stop log", work_orders: "work orders" };
  const from = words[sources.week ?? ""], was = words[sources.baseline ?? ""];
  if (d?.this_week != null && from && was && from !== was) {
    const m = Math.round(d.this_week);
    return { text: `${whole(m)} ${m === 1 ? "minute" : "minutes"} lost to stops this week, counted from ${from}. The baseline was counted from ${was}, so the two are not compared.`, tone: "neutral" };
  }
  if (!d || d.this_week == null) return { text: stopsThisWeek ? `${stopsThisWeek} stops this week.` : "No stop data for this line yet.", tone: "neutral" };
  // Brief 167: when the numbers are the pilot against its baseline (not a 7-day week), say both windows.
  if (windows && d.baseline_week != null && d.change != null) {
    const m = Math.round(d.this_week);
    const dir = Math.round(d.change) === 0 ? "the same as" : d.change < 0 ? "down from" : "up from";
    return { text: `${whole(m)} minutes lost to stops in ${windows.week.charAt(0).toLowerCase()}${windows.week.slice(1)}, ${dir} ${whole(d.baseline_week)} in ${windows.baseline.charAt(0).toLowerCase()}${windows.baseline.slice(1)}.`,
      tone: Math.round(d.change) === 0 ? "neutral" : d.change < 0 ? "good" : "bad" };
  }
  const mins = Math.round(d.this_week);
  const lead = mins === 0 ? "No minutes" : `${whole(mins)} ${mins === 1 ? "minute" : "minutes"}`;
  if (d.baseline_week == null || d.change == null) return { text: `${lead} lost to stops this week. No baseline to compare with yet.`, tone: "neutral" };
  if (Math.round(d.change) === 0) return { text: `${lead} lost to stops this week, the same as the baseline week.`, tone: "neutral" };
  const dir = d.change < 0 ? "down" : "up";
  return { text: `${lead} lost to stops this week, ${dir} from ${whole(d.baseline_week)} in the baseline week.`, tone: d.change < 0 ? "good" : "bad" };
}

/** The small line under a key number: "down from 95 min". Lower is better for all three. */
export function numberChange(n: FocusNumber): string {
  if (n.baseline_week == null) return "no baseline yet";
  if (n.change == null) return "not compared";
  if (n.change === 0) return "same as baseline";
  return `${n.change < 0 ? "down" : "up"} from ${formatMetric(n.baseline_week, n.unit)}`;
}

type Live = "running" | "stopped" | "faulted" | "idle" | "unknown";

/** "3 of 4 machines running · stopped: Cap press". The dot follows the worst state. */
export function liveSummary(machines: { name: string; state: Live | string }[]): { text: string; state: "running" | "stopped" | "idle" | "unknown" } {
  if (!machines.length) return { text: "No live signal from this line", state: "unknown" };
  const running = machines.filter((m) => m.state === "running").length;
  const down = machines.filter((m) => m.state === "stopped" || m.state === "faulted").map((m) => m.name);
  if (running === machines.length) return { text: `All ${machines.length} machine${machines.length === 1 ? "" : "s"} running`, state: "running" };
  const text = `${running} of ${machines.length} machines running${down.length ? ` · stopped: ${down.join(", ")}` : ""}`;
  return { text, state: down.length ? "stopped" : machines.some((m) => m.state === "idle") ? "idle" : "unknown" };
}

/** What is being done about the biggest loss: the first open work item on that machine, or a plain "nothing yet". */
export function lossAction(
  loss: { machine_id: string | null; machine: string; fault: string } | null,
  open: { title: string; machine_id: string | null; href: string }[],
): { text: string; href: string | null } | null {
  if (!loss) return null;
  const hit = open.find((o) => o.machine_id != null && o.machine_id === loss.machine_id);
  return hit ? { text: `Being worked on: ${hit.title}`, href: hit.href } : { text: `Nothing open on ${loss.machine} for this yet.`, href: null };
}
