/**
 * When is a PM task due (brief 104): last done + calendar interval. Used by the line roll-up "PMs due across the
 * line" and by My work. Only active tasks with a day interval have a due date; operating-hour intervals need the
 * hour meter (not here), so they say "by hours". Dates are UTC days. Pure: unit-tested.
 */
import type { PmTask } from "../pm/types";

export type DueState = "overdue" | "today" | "soon" | "later" | "never_done" | "by_hours" | "no_interval";

export interface DueInfo { state: DueState; dueOn: string | null; daysLate: number | null }

const DAY = 86_400_000;
const utcDay = (d: Date | string) => { const x = new Date(d); return Date.UTC(x.getUTCFullYear(), x.getUTCMonth(), x.getUTCDate()); };

export function pmDue(task: Pick<PmTask, "interval_days" | "interval_hours" | "last_done_at">, today: Date | string, soonDays = 7): DueInfo {
  if (!task.interval_days) return { state: task.interval_hours ? "by_hours" : "no_interval", dueOn: null, daysLate: null };
  if (!task.last_done_at) return { state: "never_done", dueOn: null, daysLate: null };
  const due = utcDay(task.last_done_at) + task.interval_days * DAY;
  const t = utcDay(today);
  const dueOn = new Date(due).toISOString().slice(0, 10);
  const late = Math.round((t - due) / DAY);
  if (late > 0) return { state: "overdue", dueOn, daysLate: late };
  if (late === 0) return { state: "today", dueOn, daysLate: 0 };
  return { state: -late <= soonDays ? "soon" : "later", dueOn, daysLate: late };
}

/** Needs doing now: overdue, due today, or a calendar task never recorded as done. */
export const isDueNow = (s: DueState) => s === "overdue" || s === "today" || s === "never_done";

export interface MachineDue { machineId: string; machineName: string; overdue: number; today: number; soon: number; neverDone: number; tasks: number }

/** Active tasks per machine, counted by due state; machines with something due now first, then by name. */
export function dueByMachine(tasks: PmTask[], today: Date | string, names: Record<string, string> = {}): MachineDue[] {
  const by = new Map<string, MachineDue>();
  for (const t of tasks) {
    if (t.status !== "active") continue;
    const row = by.get(t.machine_id) ?? { machineId: t.machine_id, machineName: names[t.machine_id] ?? t.machine_name ?? "Machine", overdue: 0, today: 0, soon: 0, neverDone: 0, tasks: 0 };
    const s = pmDue(t, today).state;
    row.tasks += 1;
    if (s === "overdue") row.overdue += 1;
    else if (s === "today") row.today += 1;
    else if (s === "soon") row.soon += 1;
    else if (s === "never_done") row.neverDone += 1;
    by.set(t.machine_id, row);
  }
  const now = (r: MachineDue) => r.overdue + r.today + r.neverDone;
  return [...by.values()].sort((a, b) => now(b) - now(a) || b.overdue - a.overdue || a.machineName.localeCompare(b.machineName));
}
