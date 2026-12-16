/** Sample usage PM for the offline demo line: a plan due soon on the Filler and one on the Cap press whose meter says
 *  "check this". Kept in memory for the session; a new plan starts at zero used (the rules run on the API). */
import type { Meter, ReadingIn, UsagePlan, UsagePlanIn } from "./types";

const day = (ago = 0) => new Date(Date.now() - ago * 86_400_000).toISOString().slice(0, 10);
const crit = (kind: UsagePlan["criteria"][number]["kind"], used: number, every: number, days_left: number | null): UsagePlan["criteria"][number] => ({
  kind, used, every, remaining: Math.max(0, every - used), pct: Math.floor((used / every) * 100),
  state: used >= every ? "due" : used >= every * 0.9 ? "warning" : "ok", days_left,
});

const SEED: UsagePlan[] = [
  { id: "up-filler", machine_id: "mach-filler", machine_name: "Filler PLC cell", line_id: "line-a1", title: "Grease the filler drive", last_done: day(32),
    state: "warning", criteria: [crit("run_hours", 455, 500, 3), crit("days", 32, 90, 58)], days_left: 3, forecast: "due in about 3 days at the current rate",
    check_this: [], suggest_ticket: false, ticket_id: null, ticket_number: null },
  { id: "up-press", machine_id: "mach-press", machine_name: "Cap press", line_id: "line-a1", title: "Check press die wear", last_done: day(20),
    state: "due", criteria: [crit("cycles", 101_500, 100_000, 0)], days_left: 0, forecast: "due now",
    check_this: ["cycles: good count: gap in the data"], suggest_ticket: true, ticket_id: null, ticket_number: null },
];

let plans: UsagePlan[] = SEED.map((p) => ({ ...p }));
const hand: Record<string, Meter["readings"]> = {};

export const sample = {
  plans: (machineId?: string): UsagePlan[] => plans.filter((p) => !machineId || p.machine_id === machineId),
  meters(machineId: string): Meter[] {
    const wired = machineId === "mach-filler" || machineId === "mach-press";
    const make = (kind: Meter["kind"], perDay: number): Meter => {
      const readings = hand[`${machineId}:${kind}`] ?? [];
      const signal = wired;
      return { kind, source: signal ? "signal" : "manual", today: signal ? Math.round(perDay / 2) : 0, last_14_days: signal ? perDay * 14 : 0,
        per_day: signal ? perDay : null, total: signal ? perDay * 40 : readings[0]?.reading ?? 0,
        check_reason: machineId === "mach-press" && kind !== "run_hours" ? "good count: gap in the data" : null, readings };
    };
    return [make("run_hours", 15), make("cycles", 5200), make("parts", 5100)];
  },
  create(machineId: string, machineName: string, lineId: string, body: UsagePlanIn): UsagePlan {
    const since = body.last_done ? Math.max(0, Math.floor((Date.now() - Date.parse(body.last_done)) / 86_400_000)) : 0;
    const every = [["run_hours", body.every_run_hours], ["cycles", body.every_cycles], ["parts", body.every_parts], ["days", body.every_days]] as const;
    const criteria = every.filter(([, n]) => n).map(([k, n]) => crit(k, k === "days" ? since : 0, n as number, k === "days" ? Math.max(0, (n as number) - since) : null));
    const days = criteria.map((c) => c.days_left).filter((d): d is number => d != null);
    const due = criteria.some((c) => c.state === "due");
    const soon = criteria.some((c) => c.state === "warning");
    const left = days.length ? Math.min(...days) : null;
    const plan: UsagePlan = { id: `up-${plans.length + 1}-${machineId}`, machine_id: machineId, machine_name: machineName, line_id: lineId, title: body.title,
      last_done: body.last_done ?? day(), state: due ? "due" : soon ? "warning" : "ok", criteria, days_left: left,
      forecast: due ? "due now" : left == null ? "no forecast: no usage in the last 14 days" : `due in about ${left} day${left === 1 ? "" : "s"} by the calendar`,
      check_this: [], suggest_ticket: false, ticket_id: null, ticket_number: null };
    plans = [...plans, plan];
    return plan;
  },
  retire(id: string) { plans = plans.filter((p) => p.id !== id); },
  ticket(id: string) { plans = plans.map((p) => (p.id === id ? { ...p, suggest_ticket: false, ticket_id: `tk-${id}`, ticket_number: 1042 } : p)); },
  reading(machineId: string, kind: Meter["kind"], body: ReadingIn) {
    const k = `${machineId}:${kind}`;
    const last = hand[k]?.[0];
    if (last && body.reading < last.reading && !body.reset) throw new Error(`The reading is lower than the last one (${last.reading}). Mark it as reset if the meter was zeroed or replaced.`);
    hand[k] = [{ day: body.day ?? day(), reading: body.reading, by_name: body.your_name, recorded_at: new Date().toISOString() }, ...(hand[k] ?? [])];
  },
};
