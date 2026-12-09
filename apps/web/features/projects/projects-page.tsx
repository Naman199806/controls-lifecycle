"use client";
/** Projects of a line, with a plant roll-up (brief 124): status, owner, due date, budget vs actual, target KPI. */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, EmptyState, Field, Input, Select, Stat, Table, Td, Th } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { createProject, listLineProjects, listPlantProjects } from "./api";
import {
  KINDS, KIND_LABEL, KPIS, KPI_LABEL, STATUSES, STATUS_LABEL, STATUS_TONE, budgetLine, dueLabel, money, parseAmount, targetLine,
} from "./logic";
import type { Kind, Kpi, Project, Status } from "./types";

const enc = encodeURIComponent;
const href = (p: Project) => `/lines/${enc(p.line_id)}/projects/${enc(p.id)}`;

function NewProject({ lineId, onDone }: { lineId: string; onDone: (p: Project) => void }) {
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
  const invalid = b === undefined || bl === undefined || tg === undefined || (bl != null && bl > 200) || (tg != null && tg > 200);
  return (
    <Card aria-label="New project" className="space-y-3 px-4 py-3">
      <h2 className="text-sm font-semibold text-ink">New project</h2>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Title"><Input aria-label="Title" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Servo capper retrofit" /></Field>
        <Field label="Owner"><Input aria-label="Owner" value={owner} onChange={(e) => setOwner(e.target.value)} placeholder="Erin Walsh" /></Field>
        <Field label="Kind"><Select aria-label="Kind" value={kind} onChange={(e) => setKind(e.target.value as Kind)}>
          {KINDS.map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}</Select></Field>
        <Field label="Due date"><Input aria-label="Due date" type="date" value={due} onChange={(e) => setDue(e.target.value)} /></Field>
        <Field label="Budget (USD)"><Input aria-label="Budget" inputMode="decimal" value={budget} onChange={(e) => setBudget(e.target.value)} placeholder="22000" /></Field>
        <Field label="Target KPI"><Select aria-label="Target KPI" value={kpi} onChange={(e) => setKpi(e.target.value as Kpi)}>
          {KPIS.map((k) => <option key={k} value={k}>{KPI_LABEL[k]}</option>)}</Select></Field>
        <Field label="Baseline (%)" hint="Where the KPI is today"><Input aria-label="Baseline" inputMode="decimal" value={baseline} onChange={(e) => setBaseline(e.target.value)} placeholder="70" /></Field>
        <Field label="Target (%)" hint="Where it should be"><Input aria-label="Target" inputMode="decimal" value={target} onChange={(e) => setTarget(e.target.value)} placeholder="73" /></Field>
      </div>
      {invalid && <p role="alert" className="text-sm text-danger">Amounts must be numbers, 0 or more; percentages up to 200.</p>}
      {err != null && <ErrorNotice error={err} />}
      <Button variant="primary" disabled={busy || invalid || !title.trim() || !owner.trim()} onClick={async () => {
        setBusy(true); setErr(null);
        try {
          const p = await createProject(lineId, { title: title.trim(), kind, owner_name: owner.trim(), due_date: due || null,
            budget: b ?? null, kpi, kpi_baseline: bl ?? null, kpi_target: tg ?? null, status: "planned" });
          setTitle(""); setBudget(""); setBaseline(""); setTarget(""); setDue(""); onDone(p);
        } catch (e) { setErr(e); } finally { setBusy(false); }
      }}>Create project</Button>
    </Card>
  );
}

function ProjectTable({ items, showLine }: { items: Project[]; showLine: boolean }) {
  return (
    <>
      <div className="hidden md:block">
        <Table aria-label="Projects">
          <thead><tr><Th>Project</Th>{showLine && <Th>Line</Th>}<Th>Status</Th><Th>Owner</Th><Th>Due</Th><Th>Budget vs actual</Th><Th>Target KPI</Th><Th>Result</Th></tr></thead>
          <tbody>
            {items.map((p) => (
              <tr key={p.id}>
                <Td><Link className="font-medium text-accent-strong hover:underline" href={href(p)}>{p.title}</Link>
                  <div className="text-xs text-ink-muted">{KIND_LABEL[p.kind]}</div></Td>
                {showLine && <Td>{p.line_name}</Td>}
                <Td><Badge tone={STATUS_TONE[p.status]}>{STATUS_LABEL[p.status]}</Badge></Td>
                <Td>{p.owner_name}</Td>
                <Td className={p.overdue ? "text-danger" : ""}>{dueLabel(p)}</Td>
                <Td className={p.over_budget ? "text-danger" : ""}>{budgetLine(p)}</Td>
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
            <p className={p.overdue ? "text-xs text-danger" : "text-xs text-ink-muted"}>Due: {dueLabel(p)}</p>
            <p className={p.over_budget ? "text-xs text-danger" : "text-xs text-ink-muted"}>{budgetLine(p)}</p>
            <p className="text-xs text-ink-muted">{targetLine(p)}</p>
            {p.result_headline && <p className="text-xs font-medium text-ink">{p.result_headline}</p>}
          </Card></li>
        ))}
      </ul>
    </>
  );
}

export function ProjectsPage({ lineId, plantId }: { lineId: string; plantId: string }) {
  const [scope, setScope] = useState<"line" | "plant">("line");
  const [status, setStatus] = useState<Status | "">("");
  const load = useLoad(() => scope === "line" ? listLineProjects(lineId, status || undefined) : listPlantProjects(plantId, status || undefined),
    [scope, lineId, plantId, status]);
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
            : <ProjectTable items={d.items} showLine={scope === "plant"} />}
        </>
      )}
      <NewProject lineId={lineId} onDone={() => load.reload()} />
    </div>
  );
}
