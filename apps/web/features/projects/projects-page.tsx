"use client";
/** Projects of a line, with a plant roll-up (brief 124): status, owner, due date, budget vs actual, target KPI. */
import Link from "next/link";
import { useMemo, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, EmptyState, Field, Input, Select, Stat, Table, Td, Th } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { addMilestone, createProject, getProject, listLineProjects, listPlantProjects } from "./api";
import { useTickets, useToday } from "@/features/tickets/store";
import { useHealth } from "@/features/project-health/api";
import { HealthBadge } from "@/features/project-health/badge";
import { nextMilestone, progress, progressText, riskReasons, toRows, type Progress } from "./board-logic";
import { applyTemplate, useAllBoards } from "./board-store";
import { buildFromTemplate, TEMPLATES, TEMPLATE_KEYS, type TemplateKey } from "./templates";
import type { MilestoneLite } from "./board-types";
import {
  KINDS, KIND_LABEL, KPIS, KPI_LABEL, STATUSES, STATUS_LABEL, STATUS_TONE, budgetLine, dueLabel, money, parseAmount, targetLine,
} from "./logic";
import type { Kind, Kpi, Project, Status } from "./types";

const enc = encodeURIComponent;
const href = (p: Project) => `/lines/${enc(p.line_id)}/projects/${enc(p.id)}`;

/** What the list adds to each project: progress, the next milestone, and why it is flagged at risk (brief 201). */
export interface Info { progress: Progress; next: MilestoneLite | null; risks: string[]; plantWide: boolean }

function NewProject({ lineId, onDone }: { lineId: string; onDone: (p: Project) => void }) {
  const [template, setTemplate] = useState<TemplateKey>("blank");
  const [start, setStart] = useState("");
  const [plantWide, setPlantWide] = useState(false);
  const [title, setTitle] = useState("");
  const [kind, setKind] = useState<Kind>("improvement");
  const [owner, setOwner] = useState("");
  const [due, setDue] = useState("");
  const [budget, setBudget] = useState("");
  const [kpi, setKpi] = useState<Kpi>("oee");
  const [baseline, setBaseline] = useState("");
  const [target, setTarget] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const b = parseAmount(budget), bl = parseAmount(baseline), tg = parseAmount(target);
  const invalid = (start && due && due < start) || b === undefined || bl === undefined || tg === undefined || (bl != null && bl > 200) || (tg != null && tg > 200);
  return (
    <Card aria-label="New project" className="space-y-3 px-4 py-3">
      <h2 className="text-sm font-semibold text-ink">New project</h2>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Title"><Input aria-label="Title" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Servo capper retrofit" /></Field>
        <Field label="Owner"><Input aria-label="Owner" value={owner} onChange={(e) => setOwner(e.target.value)} placeholder="Erin Walsh" /></Field>
        <Field label="Start from" hint={`${TEMPLATES[template].blurb}${TEMPLATES[template].default_kpi ? ` Default KPI: ${TEMPLATES[template].default_kpi}.` : ""}`}><Select aria-label="Start from" value={template} onChange={(e) => { const k = e.target.value as TemplateKey; setTemplate(k); setKind(TEMPLATES[k].project_kind); setPlantWide(TEMPLATES[k].scope === "plant"); const kpiFor = TEMPLATES[k].kpi; if (kpiFor) setKpi(kpiFor); }}>
          {TEMPLATE_KEYS.filter((k) => !TEMPLATES[k].department).map((k) => <option key={k} value={k}>{TEMPLATES[k].name}</option>)}
          <optgroup label="By department">{TEMPLATE_KEYS.filter((k) => TEMPLATES[k].department).map((k) => <option key={k} value={k}>{TEMPLATES[k].name}</option>)}</optgroup></Select></Field>
        <Field label="Start date" hint="With dates, starter items and milestones get dates"><Input aria-label="Start date" type="date" value={start} onChange={(e) => setStart(e.target.value)} /></Field>
        <Field label="Kind"><Select aria-label="Kind" value={kind} onChange={(e) => setKind(e.target.value as Kind)}>
          {KINDS.map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}</Select></Field>
        <Field label="Due date"><Input aria-label="Due date" type="date" value={due} onChange={(e) => setDue(e.target.value)} /></Field>
        <Field label="Budget (USD)"><Input aria-label="Budget" inputMode="decimal" value={budget} onChange={(e) => setBudget(e.target.value)} placeholder="22000" /></Field>
        <Field label="Target KPI"><Select aria-label="Target KPI" value={kpi} onChange={(e) => setKpi(e.target.value as Kpi)}>
          {KPIS.map((k) => <option key={k} value={k}>{KPI_LABEL[k]}</option>)}</Select></Field>
        <Field label="Baseline (%)" hint="Where the KPI is today"><Input aria-label="Baseline" inputMode="decimal" value={baseline} onChange={(e) => setBaseline(e.target.value)} placeholder="70" /></Field>
        <Field label="Target (%)" hint="Where it should be"><Input aria-label="Target" inputMode="decimal" value={target} onChange={(e) => setTarget(e.target.value)} placeholder="73" /></Field>
      </div>
      <label className="flex items-center gap-2 text-sm text-ink"><input type="checkbox" className="h-4 w-4 accent-[var(--color-accent)]" checked={plantWide} onChange={(e) => setPlantWide(e.target.checked)} />Plant-wide: work across several lines (an annual shutdown, for example)</label>
      {invalid && <p role="alert" className="text-sm text-danger">Amounts must be numbers, 0 or more; percentages up to 200; the due date cannot be before the start.</p>}
      {err != null && <ErrorNotice error={err} />}
      <Button variant="primary" disabled={busy || invalid || !title.trim() || !owner.trim()} onClick={async () => {
        setBusy(true); setErr(null);
        try {
          const p = await createProject(lineId, { title: title.trim(), kind, owner_name: owner.trim(), due_date: due || null, start_date: start || null,
            budget: b ?? null, kpi, kpi_baseline: bl ?? null, kpi_target: tg ?? null, status: "planned" });
          const starter = buildFromTemplate(template, start || null, due || null);
          // Milestones first, so each checklist item can belong to its phase.
          const ids: Record<string, string> = {};
          for (const m of starter.milestones) {
            const made = (await addMilestone(p.id, m.title, m.due_date)).milestones.find((x) => x.title === m.title);
            if (made) ids[m.title] = made.id;
          }
          await applyTemplate(p.id, p.title, { ...starter, config: { ...starter.config, scope: plantWide ? "plant" : "line" } }, [], "", ids);
          setTitle(""); setStart(""); setBudget(""); setBaseline(""); setTarget(""); setDue(""); onDone(p);
        } catch (e) { setErr(e); } finally { setBusy(false); }
      }}>Create project</Button>
    </Card>
  );
}

function ProjectTable({ items, showLine, info }: { items: Project[]; showLine: boolean; info: Record<string, Info> }) {
  const health = useHealth(items.map((p) => p.id), items.map((p) => p.updated_at + p.status).join());
  return (
    <>
      <div className="hidden md:block">
        <Table aria-label="Projects">
          <thead><tr><Th>Project</Th>{showLine && <Th>Line</Th>}<Th>Status</Th><Th>Health</Th><Th>Owner</Th><Th>Due</Th><Th>Budget vs actual</Th><Th>Progress</Th><Th>Next milestone</Th><Th>Target KPI</Th><Th>Result</Th></tr></thead>
          <tbody>
            {items.map((p) => (
              <tr key={p.id}>
                <Td><Link className="font-medium text-accent-strong hover:underline" href={href(p)}>{p.title}</Link>
                  <div className="text-xs text-ink-muted">{KIND_LABEL[p.kind]}{info[p.id]?.plantWide ? " · Plant-wide" : ""}</div>
                  {info[p.id]?.risks.length ? <span className="block text-xs font-medium text-danger">At risk: {info[p.id].risks.join("; ")}</span> : null}</Td>
                {showLine && <Td>{p.line_name}</Td>}
                <Td><Badge tone={STATUS_TONE[p.status]}>{STATUS_LABEL[p.status]}</Badge></Td>
                <Td className="max-w-64"><HealthBadge value={health[p.id]} /></Td>
                <Td>{p.owner_name}</Td>
                <Td className={p.overdue ? "text-danger" : ""}>{dueLabel(p)}</Td>
                <Td className={p.over_budget ? "text-danger" : ""}>{budgetLine(p)}</Td>
                <Td>{info[p.id] ? progressText(info[p.id].progress) : ""}</Td>
                <Td>{info[p.id]?.next ? `${info[p.id].next!.title}, ${info[p.id].next!.due_date}` : <span className="text-ink-faint">None</span>}</Td>
                <Td>{targetLine(p)}</Td>
                <Td>{p.result_headline ?? <span className="text-ink-faint">Not measured</span>}</Td>
              </tr>
            ))}
          </tbody>
        </Table>
      </div>
      <ul aria-label="Projects" className="space-y-2 md:hidden">
        {items.map((p) => (
          <li key={p.id}><Card className="space-y-1 px-4 py-3">
            <Link className="text-sm font-semibold text-accent-strong hover:underline" href={href(p)}>{p.title}</Link>
            <div className="flex flex-wrap items-center gap-2 text-xs text-ink-muted">
              <Badge tone={STATUS_TONE[p.status]}>{STATUS_LABEL[p.status]}</Badge><span>{KIND_LABEL[p.kind]}</span>
              {showLine && <span>{p.line_name}</span>}<span>{p.owner_name}</span>
            </div>
            <div><HealthBadge value={health[p.id]} /></div>
            <p className={p.overdue ? "text-xs text-danger" : "text-xs text-ink-muted"}>Due: {dueLabel(p)}</p>
            <p className={p.over_budget ? "text-xs text-danger" : "text-xs text-ink-muted"}>{budgetLine(p)}</p>
            <p className="text-xs text-ink-muted">{info[p.id] ? progressText(info[p.id].progress) : ""}{info[p.id]?.next ? ` · next: ${info[p.id].next!.title}, ${info[p.id].next!.due_date}` : ""}</p>
            {info[p.id]?.risks.length ? <p className="text-xs font-medium text-danger">At risk: {info[p.id].risks.join("; ")}</p> : null}
            <p className="text-xs text-ink-muted">{targetLine(p)}</p>
            {p.result_headline && <p className="text-xs font-medium text-ink">{p.result_headline}</p>}
          </Card></li>
        ))}
      </ul>
    </>
  );
}

export function ProjectsPage({ lineId, plantId, initialScope = "line" }: { lineId: string; plantId: string; initialScope?: "line" | "plant" }) {
  const [scope, setScope] = useState<"line" | "plant">(initialScope);
  const [status, setStatus] = useState<Status | "">("");
  const load = useLoad(() => scope === "line" ? listLineProjects(lineId, status || undefined) : listPlantProjects(plantId, status || undefined),
    [scope, lineId, plantId, status]);
  const boards = useAllBoards((load.data?.items ?? []).map((p) => p.id));
  const { tickets } = useTickets();
  const today = useToday();
  const open = useMemo(() => (load.data?.items ?? []).filter((p) => p.status !== "done" && p.status !== "dropped").slice(0, 30), [load.data]);
  const extras = useLoad(async () => Object.fromEntries((await Promise.all(open.map((p) => getProject(p.id).catch(() => null)))).filter((x) => x).map((x) => [x!.id, x!.milestones])), [open]);
  const info = useMemo<Record<string, Info>>(() => {
    const out: Record<string, Info> = {};
    for (const p of load.data?.items ?? []) {
      const b = boards[p.id];
      const ms = (extras.data?.[p.id] ?? []).map((m) => ({ id: m.id, title: m.title, due_date: m.due_date, done_on: m.done_on }));
      const prog = progress(b ? toRows(b.items, tickets, b.board) : [], today || "9999-12-31");
      out[p.id] = { progress: prog, next: nextMilestone(ms, today), risks: today ? riskReasons({ posts: b?.posts ?? [], progress: prog, milestones: ms, today, open: p.status !== "done" && p.status !== "dropped" }) : [],
        plantWide: b?.board.scope === "plant" };
    }
    return out;
  }, [load.data, boards, tickets, today, extras.data]);
  if (load.error != null) return <ErrorNotice error={load.error} />;
  const d = load.data;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <Field label="Show"><Select aria-label="Scope" value={scope} onChange={(e) => setScope(e.target.value as "line" | "plant")}>
          <option value="line">This line</option><option value="plant">Whole plant</option></Select></Field>
        <Field label="Status"><Select aria-label="Status filter" value={status} onChange={(e) => setStatus(e.target.value as Status | "")}>
          <option value="">All</option>{STATUSES.map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}</Select></Field>
      </div>
      {!d ? <SkeletonRows rows={5} label="Loading projects" /> : (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Stat label="Projects" value={d.totals.count} />
            <Stat label="In progress" value={d.totals.by_status.in_progress ?? 0} />
            <Stat label="Budget" value={money(d.totals.budget)} />
            <Stat label="Spent" value={money(d.totals.actual_cost)} tone={d.totals.actual_cost > d.totals.budget && d.totals.budget > 0 ? "danger" : undefined} />
          </div>
          {d.items.length === 0
            ? <EmptyState title="No projects here yet" body="A project is a fixture change this week or a retrofit next year. Add one below, set the KPI it should move, and Racklore checks the result from your data when it is done." />
            : <ProjectTable items={d.items} showLine={scope === "plant"} info={info} />}
        </>
      )}
      <NewProject lineId={lineId} onDone={() => load.reload()} />
    </div>
  );
}
