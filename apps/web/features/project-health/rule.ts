/** Offline mirror of `assess` in packages/rules/src/rules/project_health.py (brief 238), for the demo with no API.
 *  Both are checked against vectors.json. The KPI trend check needs the KPI library's stored values, so it is server
 *  only: the demo never guesses one. */

export type HealthValue = "on_track" | "at_risk" | "off_track";
export interface Health { health: HealthValue | null; reason: string }
export interface MilestoneFact { id: string; title: string; due: string; done_on: string | null }
export interface TicketFact { number: number; milestone_id: string | null; status: string; item_status: string; due_on: string | null }
export interface Facts {
  status: string; due: string | null; today: string; last_update: string | null;
  milestones: MilestoneFact[]; tickets: TicketFact[];
}

const DAY = 86_400_000;
const days = (from: string, to: string) => Math.round((Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / DAY);
const count = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
const text = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0);

export function assess(f: Facts): Health {
  if (f.status !== "planned" && f.status !== "in_progress") return { health: null, reason: "Only planned and running projects are judged." };
  const found: { level: HealthValue; text: string }[] = [];
  if (f.due && f.due < f.today) found.push({ level: "off_track", text: `Due date passed ${count(days(f.due, f.today), "day")} ago.` });
  const open = new Map(f.milestones.filter((m) => !m.done_on).map((m) => [m.id, m]));
  for (const m of [...open.values()].sort((a, b) => text(a.due, b.due) || text(a.title, b.title))) {
    const late = days(m.due, f.today);
    if (late > 0) found.push({ level: late >= 14 ? "off_track" : "at_risk", text: `Milestone "${m.title}" is ${count(late, "day")} late.` });
  }
  for (const t of [...f.tickets].sort((a, b) => a.number - b.number)) {
    const m = open.get(t.milestone_id ?? "");
    if (!m || t.status === "done" || t.status === "verified") continue;
    const why = t.status === "waiting" ? "is waiting" : t.item_status === "blocked" ? "is marked blocked"
      : t.due_on && t.due_on < f.today ? "is overdue" : t.due_on && t.due_on > m.due ? "is due after it" : null;
    if (why) found.push({ level: m.due < f.today ? "off_track" : "at_risk", text: `Ticket #${t.number} ${why} and blocks "${m.title}".` });
  }
  if (f.status === "in_progress" && f.last_update) {
    const quiet = days(f.last_update, f.today);
    if (quiet >= 14) found.push({ level: quiet >= 35 ? "off_track" : "at_risk", text: `No update for ${count(quiet, "day")}.` });
  }
  if (!found.length) return { health: "on_track", reason: "On the facts: no milestone is late, nothing blocks one and the dates hold." };
  const sorted = [...found.filter((r) => r.level === "off_track"), ...found.filter((r) => r.level !== "off_track")];
  return { health: sorted[0].level, reason: sorted.map((r) => r.text).join(" ") };
}
