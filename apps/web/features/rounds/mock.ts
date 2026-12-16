/**
 * Sample data for operator rounds when no API is configured (brief 218), kept in localStorage. One sample round on
 * Filler line 1 with a fortnight of history; rounds you write yourself come from the sample line book once approved.
 */
import { book } from "../line-book/api";
import { listLines, listMachines } from "../plants/api";
import { contentToRows, isAbnormal, periodStatus, problem, toCheckpoints } from "./logic";
import type { Checkpoint, Compliance, Frequency, Period, Round, Rounds, RunIn, RunResult, Schedule, Totals, Trend } from "./types";

const KEY = "racklore.rounds.mock.v1";
const SAMPLE = "sample-round-line-a1";
const DAY = 86_400_000;
export const MOCK_TEAMS = [{ id: "team-maintenance", name: "Maintenance" }, { id: "team-production", name: "Production" }, { id: "team-quality", name: "Quality" }];

interface Sched extends Schedule { created_at: string }
interface Run { client_id: string; section_id: string; period_start: string | null; finished_at: string }
interface Finding { section_id: string; checkpoint_id: string; machine_id: string | null; machine_name: string; label: string; answer: string; at: string; ticket_id: string | null; ticket_number: number | null }
interface Link { section_id: string; checkpoint_id: string; machine_id: string | null; ticket_id: string | null; ticket_number: number | null; project_id: string | null; project_title: string | null }
interface Db { schedules: Record<string, Sched>; runs: Run[]; findings: Finding[]; links: Link[] }

export type MakeTicket = (t: { title: string; description: string; line_id: string; line_name: string; machine_id: string | null; machine_name: string; round_title: string }) => Promise<{ id: string; number: number }>;

const midnight = (t: number) => { const d = new Date(t); d.setHours(0, 0, 0, 0); return d.getTime(); };
const GRACE: Record<Frequency, number> = { shift: 2 * 3600_000, daily: 4 * 3600_000, weekly: DAY };

export function mockPeriods(frequency: Frequency, since: number, until: number): Period[] {
  const out: Period[] = [];
  for (let day = midnight(since) - 8 * DAY; day <= until + DAY; day = midnight(day + DAY + 3 * 3600_000)) {
    const spans: [number, number][] = frequency === "daily" ? [[day, day + DAY]]
      : frequency === "weekly" ? (new Date(day).getDay() === 1 ? [[day, day + 7 * DAY]] : [])
      : [6, 14, 22].map((h) => [day + h * 3600_000, day + (h + 8) * 3600_000] as [number, number]);
    for (const [a, b] of spans) {
      if (b > since && a < until) out.push({ start: new Date(a).toISOString(), end: new Date(b).toISOString(), late_until: new Date(b + GRACE[frequency]).toISOString(), finished_at: null });
    }
  }
  return out;
}

/** A week of history: done, done, late, one skipped (no run), then done, done. Today is simply due. */
function seed(): Db {
  const today = midnight(Date.now());
  const iso = (days: number, hours: number) => new Date(today - days * DAY + hours * 3600_000).toISOString();
  const runs: Run[] = ([[6, 9], [5, 10], [4, 26], [2, 9], [1, 8]] as const).map(([d, h], i) => ({ client_id: `seed-${i}`, section_id: SAMPLE, period_start: iso(d, 0), finished_at: iso(d, h) }));
  const air = { section_id: SAMPLE, checkpoint_id: "air", machine_id: "mach-press", machine_name: "Cap press", label: "Air pressure", ticket_id: null, ticket_number: null };
  return {
    schedules: { [SAMPLE]: { frequency: "daily", team_id: "team-maintenance", tz: "UTC", created_at: iso(6, 0) } },
    runs, links: [],
    findings: [{ ...air, answer: "4.8 bar", at: iso(5, 10) }, { ...air, answer: "4.6 bar", at: iso(2, 9) }],
  };
}

function save(db: Db): void { try { window.localStorage.setItem(KEY, JSON.stringify(db)); } catch { /* private mode */ } }
function load(): Db {
  try { const raw = window.localStorage.getItem(KEY); if (raw) return JSON.parse(raw) as Db; } catch { /* start again */ }
  const db = seed();
  save(db);
  return db;
}

const sampleCheckpoints = (): Checkpoint[] => toCheckpoints(contentToRows({ rows: [
  { id: "guard", cells: { check: "Guard closed and clean", machine: "Cap press", type: "ok" } },
  { id: "air", cells: { check: "Air pressure", machine: "Cap press", type: "reading", unit: "bar", min: "5.5", max: "7" } },
  { id: "oil", cells: { check: "Gearbox oil level", machine: "Filler PLC cell", area: "Drive side", type: "choice", choices: "Full, Low, Empty", normal: "Full" } },
] }), [{ id: "mach-press", name: "Cap press" }, { id: "mach-filler", name: "Filler PLC cell" }]);

interface Template { section_id: string; title: string; version: number; page_kind: "line"; line_id: string; line_name: string; checkpoints: Checkpoint[] }

async function templates(plantId: string, lineId?: string): Promise<Template[]> {
  const lines = (await listLines(plantId)).filter((l) => !lineId || l.id === lineId);
  const out: Template[] = [];
  for (const l of lines) {
    const base = { page_kind: "line" as const, line_id: l.id, line_name: l.name };
    if (l.id === "line-a1") out.push({ ...base, section_id: SAMPLE, title: "Filler line daily care", version: 1, checkpoints: sampleCheckpoints() });
    const machines = await listMachines(l.id);
    const page = await book.linePage(l.id).catch(() => null);
    for (const s of page?.sections ?? []) {
      if (s.type !== "rounds" || s.version < 1) continue;
      const checkpoints = toCheckpoints(contentToRows(s.content as never), machines);
      if (checkpoints.length) out.push({ ...base, section_id: s.id, title: s.title, version: s.version, checkpoints });
    }
  }
  return out;
}

export async function mockRounds(plantId: string, lineId?: string): Promise<Rounds> {
  const all = await templates(plantId, lineId);
  const db = load(), now = Date.now();
  const rounds: Round[] = all.map((t) => {
    const s = db.schedules[t.section_id];
    const periods = s ? mockPeriods(s.frequency, Math.max(now - GRACE[s.frequency], Date.parse(s.created_at)), now + 2 * DAY).map((p) => ({
      ...p, finished_at: db.runs.find((r) => r.section_id === t.section_id && r.period_start === p.start)?.finished_at ?? null,
    })) : [];
    const machine_ids = [...new Set(t.checkpoints.map((c) => c.machine_id).filter((x): x is string => !!x))].sort();
    return { ...t, machine_ids, schedule: s ? { frequency: s.frequency, team_id: s.team_id, tz: s.tz } : null, periods };
  });
  return { teams: MOCK_TEAMS, rounds };
}

export function mockSchedule(sectionId: string, s: Schedule): Schedule {
  const db = load();
  db.schedules[sectionId] = { ...s, created_at: db.schedules[sectionId]?.created_at ?? new Date().toISOString() };
  save(db);
  return s;
}

export async function mockSync(plantId: string, items: RunIn[], makeTicket: MakeTicket): Promise<RunResult[]> {
  const all = await templates(plantId);
  const results: RunResult[] = [];
  for (const run of items) {
    const db = load();
    if (db.runs.some((r) => r.client_id === run.client_id)) { results.push({ client_id: run.client_id, status: "duplicate", tickets: [] }); continue; }
    const t = all.find((x) => x.section_id === run.section_id);
    const bad = t?.checkpoints.map((c) => { const why = problem(c, run.answers[c.id], false); return why ? `${c.label}: ${why}` : null; }).find(Boolean);
    if (!t || bad) { results.push({ client_id: run.client_id, status: "rejected", error: bad || "That round no longer exists.", tickets: [] }); continue; }
    const tickets: NonNullable<RunResult["tickets"]> = [];
    for (const c of t.checkpoints) {
      const a = run.answers[c.id];
      if (!isAbnormal(c, a)) continue;
      const answer = c.type === "reading" ? `${a.value} ${c.unit}`.trim() : c.type === "choice" ? String(a.choice) : "Not OK";
      const open = db.findings.filter((f) => f.section_id === run.section_id && f.checkpoint_id === c.id && f.ticket_id).at(-1);
      const made = open ? { id: open.ticket_id as string, number: open.ticket_number as number }
        : await makeTicket({
          title: `${c.machine_name || c.area || t.title}: ${c.label} (${answer})`,
          description: [`Round: ${t.title}`, `Found: ${answer}`, a.note ? `Note: ${a.note}` : ""].filter(Boolean).join("\n"),
          line_id: t.line_id, line_name: t.line_name, machine_id: c.machine_id ?? null, machine_name: c.machine_name ?? "", round_title: t.title,
        });
      db.findings.push({ section_id: run.section_id, checkpoint_id: c.id, machine_id: c.machine_id ?? null, machine_name: c.machine_name || "No machine", label: c.label, answer, at: run.finished_at, ticket_id: made.id, ticket_number: made.number });
      tickets.push({ checkpoint_id: c.id, label: c.label, ticket_id: made.id, number: made.number, created: !open });
    }
    db.runs.push({ client_id: run.client_id, section_id: run.section_id, period_start: run.period_start ?? null, finished_at: run.finished_at });
    save(db);
    results.push({ client_id: run.client_id, status: "saved", tickets });
  }
  return results;
}

export function totals(statuses: string[]): Totals {
  const n = (s: string) => statuses.filter((x) => x === s).length;
  const done = n("done"), late = n("late"), skipped = n("skipped"), closed = done + late + skipped;
  return { done, late, skipped, open: statuses.length - closed, on_time_pct: closed ? Math.round((100 * done) / closed) : null };
}

export async function mockCompliance(plantId: string, lineId: string | undefined, days: number): Promise<Compliance> {
  const all = await templates(plantId, lineId);
  const db = load(), now = new Date(), since = now.getTime() - days * DAY;
  const byTeam = new Map<string, string[]>();
  const rounds: Compliance["rounds"] = [];
  for (const t of all) {
    const s = db.schedules[t.section_id];
    if (!s) continue;
    const history = mockPeriods(s.frequency, Math.max(since, Date.parse(s.created_at)), now.getTime()).map((p) => {
      const finished_at = db.runs.find((r) => r.section_id === t.section_id && r.period_start === p.start)?.finished_at ?? null;
      return { start: p.start, status: periodStatus({ ...p, finished_at }, now), finished_at };
    });
    const team = MOCK_TEAMS.find((x) => x.id === s.team_id)?.name ?? "No team";
    const statuses = history.map((h) => h.status);
    byTeam.set(team, [...(byTeam.get(team) ?? []), ...statuses]);
    rounds.push({ section_id: t.section_id, title: t.title, line_id: t.line_id, line_name: t.line_name, frequency: s.frequency, team_name: team, totals: totals(statuses), history });
  }
  const ids = new Set(all.map((t) => t.section_id));
  const trends = new Map<string, Trend>();
  for (const f of db.findings.filter((x) => ids.has(x.section_id) && Date.parse(x.at) >= since).sort((a, b) => b.at.localeCompare(a.at))) {
    const key = `${f.section_id}|${f.checkpoint_id}|${f.machine_id}`;
    let tr = trends.get(key);
    if (!tr) {
      tr = {
        section_id: f.section_id, checkpoint_id: f.checkpoint_id, machine_id: f.machine_id, machine_name: f.machine_name, label: f.label, count: 0,
        last_answer: f.answer, last_at: f.at, weeks: Array<number>(Math.ceil(days / 7)).fill(0), ticket_id: f.ticket_id, ticket_number: f.ticket_number,
        ticket_status: f.ticket_id ? "new" : null, links: db.links.filter((l) => `${l.section_id}|${l.checkpoint_id}|${l.machine_id}` === key),
      };
      trends.set(key, tr);
    }
    tr.count += 1;
    tr.weeks[tr.weeks.length - 1 - Math.min(tr.weeks.length - 1, Math.max(0, Math.floor((now.getTime() - Date.parse(f.at)) / (7 * DAY))))] += 1;
  }
  return { days, rounds, teams: [...byTeam].map(([team_name, v]) => ({ team_name, totals: totals(v) })), trends: [...trends.values()].sort((a, b) => b.count - a.count) };
}

export function mockLink(l: Link): void {
  const db = load();
  db.links.push(l);
  save(db);
}
