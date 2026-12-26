"use client";
/** /lines/[id]/rounds (brief 218): were the rounds done, what keeps failing, and the round templates with their schedule. */
import Link from "next/link";
import { useState } from "react";
import { DataTable, type Column } from "@/components/ui/data-table";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, cx, Skeleton } from "@/components/ui/primitives";
import { useT } from "../../lib/i18n/use-locale";
import { AreaFilter, useScopeText } from "../line-areas/area-filter";
import { useLineArea } from "../line-areas/use-line-area";
import { book } from "../line-book/api";
import { getLine, listMachines } from "../plants/api";
import { useLoad } from "../plants/use-load";
import { listLineProjects } from "../projects/api";
import { useTickets } from "../tickets/store";
import { getCompliance, linkTrend, listRounds, setSchedule } from "./api";
import { contentToRows, limitsLabel } from "./logic";
import { TemplateEditor, type Editing } from "./template-editor";
import { MiniBars } from "@/components/charts";
import type { Compliance as ComplianceData, Frequency, Round, Status, Team, Totals, Trend } from "./types";
import { Needs } from "@/features/write-access/needs";

const SELECT = "min-h-11 rounded-md border border-ink/40 bg-surface px-2 text-sm text-ink";
const BLOCK: Record<Status, string> = { done: "bg-success", late: "bg-accent", skipped: "bg-danger", due: "bg-ink/20", overdue: "bg-ink/20" };

function Counts({ t }: { t: Totals }) {
  return (
    <span className="tabular-nums">
      <b>{t.done}</b> done · <b>{t.late}</b> late · <b className={t.skipped ? "text-danger" : ""}>{t.skipped}</b> skipped
      {t.on_time_pct != null && <> · {t.on_time_pct}% on time</>}
    </span>
  );
}

function LinkTrend({ lineId, trend, onLinked }: { lineId: string; trend: Trend; onLinked: () => void }) {
  const { tickets } = useTickets();
  const projects = useLoad(async () => (await listLineProjects(lineId).catch(() => null))?.items ?? [], [lineId]);
  const [pick, setPick] = useState("");
  const [error, setError] = useState<unknown>(null);
  const mine = tickets.filter((t) => t.line_id === lineId);
  const link = async () => {
    const [kind, id] = [pick.slice(0, 1), pick.slice(2)];
    const ticket = mine.find((t) => t.id === id), project = projects.data?.find((p) => p.id === id);
    setError(null);
    try {
      if (kind === "t" && ticket) await linkTrend(trend as never, { ticket: { id, number: Number(String(ticket.number).replace(/\D/g, "")) } });
      else if (kind === "p" && project) await linkTrend(trend as never, { project: { id, title: project.title } });
      else return;
      setPick("");
      onLinked();
    } catch (e) { setError(e); }
  };
  return (
    <div className="flex flex-wrap items-center gap-2">
      <select aria-label={`Ticket or project for ${trend.label}`} className={cx(SELECT, "max-w-full")} value={pick} onChange={(e) => setPick(e.target.value)}>
        <option value="">Link to a ticket or project…</option>
        {!!mine.length && <optgroup label="Tickets">{mine.map((t) => <option key={t.id} value={`t:${t.id}`}>{t.number} {t.title}</option>)}</optgroup>}
        {!!projects.data?.length && <optgroup label="Projects">{projects.data.map((p) => <option key={p.id} value={`p:${p.id}`}>{p.title}</option>)}</optgroup>}
      </select>
      <Button onClick={() => void link()} disabled={!pick}>Link</Button>
      {error != null && <ErrorNotice error={error} />}
    </div>
  );
}

type ComplianceRow = ComplianceData["rounds"][number];
const FREQ_LABEL = (f: string) => (f === "daily" ? "Every day" : f === "weekly" ? "Every week" : "Every shift");
const complianceColumns: Column<ComplianceRow>[] = [
  { id: "round", header: "Round", pinned: true, phone: 1, value: (r) => r.title },
  { id: "team", header: "Team", filter: "select", value: (r) => r.team_name },
  { id: "freq", header: "Schedule", filter: "select", value: (r) => FREQ_LABEL(r.frequency) },
  { id: "result", header: "Result", phone: 2, value: (r) => `${r.totals.done} done · ${r.totals.late} late · ${r.totals.skipped} skipped${r.totals.on_time_pct != null ? ` · ${r.totals.on_time_pct}% on time` : ""}`,
    sortValue: (r) => r.totals.on_time_pct ?? -1, cell: (r) => <Counts t={r.totals} /> },
  { id: "history", header: "History", phone: 3, sortable: false, noExport: true, value: () => "", cell: (r) => (
    <ol aria-label={`History of ${r.title}, oldest first`} className="flex flex-wrap gap-1">
      {r.history.map((h) => {
        const text = `${new Date(h.start).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}: ${h.status}`;
        return <li key={h.start} title={text} className={cx("h-4 w-3 rounded-sm", BLOCK[h.status])}><span className="sr-only">{text}</span></li>;
      })}
    </ol>) },
];

interface Where { plantId: string; lineId: string; area?: string; only: string | null }

function Compliance({ plantId, lineId, area, only }: Where) {
  const [days, setDays] = useState(14);
  const got = useLoad(() => getCompliance(plantId, lineId, days, area), [plantId, lineId, days, area]);
  const c = got.data;
  return (
    <div className="space-y-6">
      <section aria-label="Compliance" className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-lg font-semibold">Were the rounds done?{only && <span className="block text-sm font-normal text-ink-muted">{only}</span>}</h2>
          <label className="text-sm">Last <select className={SELECT} value={days} onChange={(e) => setDays(Number(e.target.value))}>
            <option value={7}>7 days</option><option value={14}>14 days</option><option value={30}>30 days</option><option value={90}>90 days</option>
          </select></label>
        </div>
        {got.error != null && <ErrorNotice error={got.error} />}
        {!c ? <Skeleton className="h-24 w-full" /> : c.rounds.length === 0 ? <p className="text-sm text-ink-muted">No scheduled rounds yet. Give a round a schedule under Round templates.</p> : (
          <>
            <DataTable<ComplianceRow> tableId="round-compliance" label="Were the rounds done" noun={{ one: "round", many: "rounds" }} columns={complianceColumns}
              rows={c.rounds} rowId={(r) => r.section_id} rowTestId="compliance-round" maxHeightClass="max-h-none" />
            <p className="text-xs text-ink-muted">Green: done in time. Amber: done late. Red: skipped. Grey: still open.</p>
            <ul aria-label="By team" className="text-sm">
              {c.teams.map((t) => <li key={t.team_name}><b>{t.team_name}</b>: <Counts t={t.totals} /></li>)}
            </ul>
          </>
        )}
      </section>
      <section aria-label="Abnormal findings" className="space-y-2">
        <h2 className="text-lg font-semibold">What keeps being found{only && <span className="block text-sm font-normal text-ink-muted">{only}</span>}</h2>
        {!c ? <Skeleton className="h-16 w-full" /> : c.trends.length === 0 ? <p className="text-sm text-ink-muted">No abnormal findings in this period.</p> : (
          <ul className="space-y-2">
            {c.trends.map((t) => (
              <li key={`${t.section_id}-${t.checkpoint_id}-${t.machine_id}`} data-testid="trend" className="space-y-2 rounded-lg border border-ink/30 bg-surface p-3 text-sm">
                <div className="flex flex-wrap items-end justify-between gap-3">
                  <div>
                    <p className="font-semibold">{t.machine_name}: {t.label}</p>
                    <p className="text-ink-muted">{t.count} time{t.count === 1 ? "" : "s"} · last {t.last_answer} on {new Date(t.last_at).toLocaleDateString()}</p>
                  </div>
                  <MiniBars values={t.weeks} label="Findings per week, oldest first" />
                </div>
                <p className="flex flex-wrap gap-3">
                  {t.ticket_id && <Link className="font-semibold underline" href={`/tickets/${encodeURIComponent(t.ticket_id)}`}>Ticket {t.ticket_number}</Link>}
                  {(t.links ?? []).map((l) => (l.ticket_id
                    ? <Link key={l.ticket_id} data-testid="trend-link" className="underline" href={`/tickets/${encodeURIComponent(l.ticket_id)}`}>Linked ticket {l.ticket_number}</Link>
                    : <Link key={l.project_id} data-testid="trend-link" className="underline" href={`/projects/${encodeURIComponent(l.project_id ?? "")}`}>Linked project: {l.project_title}</Link>))}
                </p>
                <LinkTrend lineId={lineId} trend={t} onLinked={got.reload} />
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

function ScheduleForm({ round, teams, onSaved }: { round: Round; teams: Team[]; onSaved: () => void }) {
  const [frequency, setFrequency] = useState<Frequency>(round.schedule?.frequency ?? "daily");
  const [team, setTeam] = useState(round.schedule?.team_id ?? "");
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const save = async () => {
    setError(null);
    try {
      await setSchedule(round.section_id, { frequency, team_id: team || null, tz: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC" });
      setSaved(true);
      onSaved();
    } catch (e) { setError(e); }
  };
  return (
    <div className="flex flex-wrap items-center gap-2">
      <select aria-label={`How often: ${round.title}`} className={SELECT} value={frequency} onChange={(e) => { setFrequency(e.target.value as Frequency); setSaved(false); }}>
        <option value="shift">Every shift</option><option value="daily">Daily</option><option value="weekly">Weekly</option>
      </select>
      <select aria-label={`Team: ${round.title}`} className={SELECT} value={team} onChange={(e) => { setTeam(e.target.value); setSaved(false); }}>
        <option value="">No team</option>
        {teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
      </select>
      <Needs action="plant_settings.maintenance"><Button onClick={() => void save()}>Save schedule</Button></Needs>
      {saved && <span role="status" className="text-sm text-success">Saved</span>}
      {error != null && <ErrorNotice error={error} />}
    </div>
  );
}

function Templates({ plantId, lineId, area, only }: Where) {
  const got = useLoad(() => listRounds(plantId, lineId, area), [plantId, lineId, area]);
  const page = useLoad(() => book.linePage(lineId), [lineId]);
  const machines = useLoad(async () => (await listMachines(lineId)).map((m) => m.name), [lineId]);
  const [editing, setEditing] = useState<Editing | null>(null);
  const waiting = (page.data?.sections ?? []).filter((s) => s.type === "rounds" && s.open_changes > 0);

  if (editing) return <TemplateEditor lineId={lineId} machines={machines.data ?? []} editing={editing} onClose={() => { setEditing(null); got.reload(); page.reload(); }} />;
  return (
    <section aria-label="Round templates" className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold">Round templates{only && <span className="block text-sm font-normal text-ink-muted">{only}</span>}</h2>
        <Button onClick={() => setEditing({ sectionId: null, title: "", rows: [] })}>New round</Button>
      </div>
      {got.error != null && <ErrorNotice error={got.error} />}
      {waiting.map((s) => (
        <p key={s.id} data-testid="round-waiting" className="rounded-md border border-accent bg-accent-soft px-3 py-2 text-sm">
          {s.title}: a change is waiting for approval. <Link className="font-semibold underline" href={`/book/${encodeURIComponent(s.page_id)}`}>Open in the line book</Link>
        </p>
      ))}
      {!got.data ? <Skeleton className="h-24 w-full" /> : got.data.rounds.length === 0 ? <p className="text-sm text-ink-muted">No approved rounds yet.</p> : (
        <ul className="space-y-2">
          {got.data.rounds.map((r) => (
            <li key={r.section_id} data-testid="template" className="space-y-2 rounded-lg border border-ink/30 bg-surface p-3 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="font-semibold">{r.title} <span className="font-normal text-ink-muted">· version {r.version}</span></p>
                {page.data?.sections.some((s) => s.id === r.section_id) && (
                  <Button onClick={() => {
                    const s = page.data?.sections.find((x) => x.id === r.section_id);
                    if (s) setEditing({ sectionId: s.id, title: s.title, rows: contentToRows(s.content as never) });
                  }}>Change checkpoints</Button>
                )}
              </div>
              <ol className="list-decimal pl-5">
                {r.checkpoints.map((c) => <li key={c.id}>{[c.machine_name, c.label].filter(Boolean).join(": ")}{c.type === "reading" ? ` (${limitsLabel(c)})` : ""}</li>)}
              </ol>
              <ScheduleForm round={r} teams={got.data?.teams ?? []} onSaved={got.reload} />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function LineRounds({ lineId }: { lineId: string }) {
  const line = useLoad(() => getLine(lineId), [lineId]);
  const [tab, setTab] = useState<"compliance" | "templates">("compliance");
  const plantId = line.data?.plant_id;
  const areas = useLineArea(lineId);
  const scopeText = useScopeText();
  const { t: tr } = useT();
  const where = { area: areas.area, only: areas.scope ? scopeText(areas.scope) : null };
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-xl font-bold">Operator rounds</h1>
        <Link href="/floor/rounds" className="text-sm font-semibold underline">Do a round on the phone</Link>
      </div>
      <div className="flex gap-2">
        {(["compliance", "templates"] as const).map((t) => (
          <Button key={t} aria-pressed={tab === t} className={tab === t ? "font-bold underline" : ""} onClick={() => setTab(t)}>{t === "compliance" ? "Compliance" : "Round templates"}</Button>
        ))}
      </div>
      <AreaFilter state={areas} className="mb-0" />
      {areas.scope && <p className="text-sm text-ink-muted">{tr("area.rounds_note")}</p>}
      {line.error != null && <ErrorNotice error={line.error} />}
      {!plantId || !areas.ready ? <Skeleton className="h-24 w-full" /> : tab === "compliance" ? <Compliance plantId={plantId} lineId={lineId} {...where} /> : <Templates plantId={plantId} lineId={lineId} {...where} />}
    </div>
  );
}
