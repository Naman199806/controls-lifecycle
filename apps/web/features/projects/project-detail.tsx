"use client";
/** One project (brief 124): facts, the result check with its data window and source, payback, timeline, links
 *  (references to proposals, roadmap scenarios and workspace drafts, never copies) and updates. */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { ProjectEstimateCard } from "@/features/line-sim/project-estimate";
import { Badge, Button, Card, CardHeader, Field, Input, Select, cx } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import {
  PROJECTS_USE_API, addLink, addMilestone, addUpdate, deleteMilestone, getProject, listLinkable, patchMilestone, recheckResult,
  removeLink, setStatus, updateProject,
} from "./api";
import {
  KIND_LABEL, LABEL_TEXT, LABEL_TONE, LINK_LABEL, STATUSES, STATUS_LABEL, STATUS_TONE, budgetLine, dueLabel, groupLinks, money,
  paybackLine, parseAmount, pct, targetLine,
} from "./logic";
import { Timeline } from "./timeline";
import { ProjectBoard } from "./project-board";
import { ProjectHome } from "./project-home";
import { HealthAndUpdate } from "@/features/project-health/weekly-update";
import type { Layout } from "./board-types";
import { HowWeGotThis } from "@/features/impact/how-we-got-this";
import { impactHeadline } from "@/features/impact/logic";
import type { Impact, Milestone, ProjectDetail, Result, Status } from "./types";
import { Needs } from "@/features/write-access/needs";
import dynamic from "next/dynamic";

const SourceNote = dynamic(() => import("@/features/data-source/source-note"), { loading: () => null });   // brief 373: its own fallback, or the page blanks while it loads

function Window({ impact }: { impact: Impact }) {
  const rows: [string, typeof impact.before][] = [["Before", impact.before], ["After", impact.after]];
  return (
    <dl className="grid gap-3 sm:grid-cols-2" aria-label="Data window">
      {rows.map(([name, s]) => (
        <div key={name} className="rounded-md bg-surface-sunken px-3 py-2">
          <dt className="text-xs font-medium text-ink-muted">{name}: {s.start} to {s.end}</dt>
          <dd className="text-sm text-ink"><span className="font-semibold tabular-nums">{pct(s.value)}</span> {impact.kpi_label} over {s.production_days} production days</dd>
        </div>
      ))}
    </dl>
  );
}

function ResultCard({ r, lineId, onRecheck, busy }: { r: Result; lineId: string | null; onRecheck: () => void; busy: boolean }) {
  const i = r.impact, pb = r.payback;
  return (
    <Card aria-label="Result check">
      <CardHeader title="Result check" subtitle={r.label}
        actions={<Needs action="projects.edit"><Button size="sm" disabled={busy} onClick={onRecheck}>Check again</Button></Needs>} />
      <div className="space-y-3 px-4 py-3">
        <p className="flex flex-wrap items-center gap-2 text-base font-semibold text-ink">
          <Badge tone={LABEL_TONE[i.label]}>{LABEL_TEXT[i.label]}</Badge>
          <span data-testid="result-headline">{i.headline}</span>
        </p>
        {i.label === "not_enough_data" ? <p className="text-sm text-ink-muted">{i.reason}</p> : (
          <>
            <Window impact={i} />
            {lineId && <SourceNote lineId={lineId} from={i.before.start} to={i.after.end} />}
            <p className="text-xs text-ink-muted">Confidence: {i.confidence}. A change counts when it is bigger than the noise band of {i.threshold_points?.toFixed(2)} points.
              {i.target_reached != null && (i.target_reached ? " The target was reached." : " The target was not reached.")}</p>
          </>
        )}
        {i.warnings.map((w) => <p key={w} className="text-xs text-ink-muted">Note: {w}</p>)}
        <p className="text-xs text-ink-faint">Source: {i.source}{i.data_sources.length > 0 && ` Data: ${i.data_sources.join(", ")}.`}</p>
        {r.downtime && (
          <div aria-label="Downtime minutes recovered" className="space-y-2 rounded-md border border-line px-3 py-2">
            <p className="text-sm font-semibold text-ink">Downtime: <span data-testid="downtime-line">{impactHeadline(r.downtime)}</span></p>
            <HowWeGotThis impact={r.downtime} />
          </div>
        )}
        <div aria-label="Payback" className="rounded-md border border-line px-3 py-2">
          <p className="text-sm font-semibold text-ink">Payback: <span data-testid="payback-line">{paybackLine(pb)}</span></p>
          {pb.status === "ok" && (
            <p className="mt-1 text-xs text-ink-muted">{money(pb.actual_cost)} spent against about {money(pb.value_per_year)} a year at {money(pb.downtime_cost_per_hour)} per downtime hour. {pb.formula}</p>
          )}
        </div>
      </div>
    </Card>
  );
}

function Facts({ p, onSaved }: { p: ProjectDetail; onSaved: (d: ProjectDetail) => void }) {
  const [cost, setCost] = useState(p.actual_cost == null ? "" : String(p.actual_cost));
  const [err, setErr] = useState<unknown>(null);
  const n = parseAmount(cost);
  return (
    <Card aria-label="Project facts">
      <CardHeader title="Facts" />
      <dl className="grid gap-x-6 gap-y-2 px-4 py-3 text-sm sm:grid-cols-2">
        {([["Owner", p.owner_name], ["Sponsor", p.sponsor ?? "None"], ["Kind", KIND_LABEL[p.kind]], ["Due", dueLabel(p)],
          ["Budget vs actual", budgetLine(p)], ["Target KPI", targetLine(p)], ["Completed", p.completed_on ?? "Not yet"]] as const).map(([k, v]) => (
          <div key={k}><dt className="text-xs text-ink-muted">{k}</dt><dd className="text-ink">{v}</dd></div>
        ))}
      </dl>
      <div className="flex flex-wrap items-end gap-2 border-t border-line px-4 py-3">
        <Field label="Actual cost (USD)"><Input aria-label="Actual cost" inputMode="decimal" value={cost} onChange={(e) => setCost(e.target.value)} /></Field>
        <Needs action="projects.edit"><Button disabled={n === undefined} onClick={async () => { setErr(null); try { onSaved(await updateProject(p.id, { actual_cost: n ?? null })); } catch (e) { setErr(e); } }}>Save cost</Button></Needs>
        {err != null && <ErrorNotice error={err} />}
      </div>
    </Card>
  );
}

function Links({ p, onSaved }: { p: ProjectDetail; onSaved: (d: ProjectDetail) => void }) {
  const options = useLoad(() => listLinkable(p.line_id), [p.line_id]);
  const [pick, setPick] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const groups = groupLinks(p.links);
  const linked = new Set(p.links.map((l) => `${l.kind}:${l.ref_id}`));
  const free = (options.data ?? []).filter((o) => !linked.has(`${o.kind}:${o.id}`));
  const run = async (f: () => Promise<ProjectDetail>) => { setErr(null); try { onSaved(await f()); setPick(""); } catch (e) { setErr(e); } };
  return (
    <Card aria-label="Linked work">
      <CardHeader title="Linked work" subtitle="References to existing items, not copies" />
      <div className="space-y-3 px-4 py-3">
        {p.links.length === 0 && <p className="text-sm text-ink-muted">Nothing linked. Link the improvement proposal, roadmap scenario or workspace draft this project came from.</p>}
        {(Object.keys(groups) as (keyof typeof groups)[]).filter((k) => groups[k].length > 0).map((k) => (
          <div key={k}>
            <h3 className="text-xs font-semibold text-ink-muted">{LINK_LABEL[k]}</h3>
            <ul className="mt-1 space-y-1">
              {groups[k].map((l) => (
                <li key={l.id} className="flex items-center justify-between gap-2 text-sm">
                  {l.href ? <Link className="text-accent-strong hover:underline" href={l.href}>{l.title ?? "Item no longer available"}</Link> : <span>{l.title ?? "Item no longer available"}</span>}
                  <button type="button" className="h-10 px-2 text-xs text-ink-muted hover:text-danger md:h-8" aria-label={`Unlink ${l.title ?? "item"}`}
                    onClick={() => run(() => removeLink(p.id, l.id))}>Unlink</button>
                </li>
              ))}
            </ul>
          </div>
        ))}
        <div className="flex flex-wrap items-end gap-2">
          <Field label="Link an item"><Select aria-label="Link an item" value={pick} onChange={(e) => setPick(e.target.value)} disabled={free.length === 0}>
            <option value="">{free.length === 0 ? "Nothing left to link" : "Choose…"}</option>
            {free.map((o) => <option key={`${o.kind}:${o.id}`} value={`${o.kind}:${o.id}`}>{LINK_LABEL[o.kind]}: {o.title}</option>)}
          </Select></Field>
          <Needs action="projects.edit"><Button disabled={!pick} onClick={() => { const [kind, ...rest] = pick.split(":"); void run(() => addLink(p.id, kind as never, rest.join(":"))); }}>Link</Button></Needs>
        </div>
        {err != null && <ErrorNotice error={err} />}
      </div>
    </Card>
  );
}

function Timelines({ p, onSaved }: { p: ProjectDetail; onSaved: (d: ProjectDetail) => void }) {
  const [title, setTitle] = useState("");
  const [due, setDue] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const run = async (f: () => Promise<ProjectDetail>) => { setBusy(true); setErr(null); try { onSaved(await f()); } catch (e) { setErr(e); } finally { setBusy(false); } };
  const today = new Date().toISOString().slice(0, 10);
  return (
    <Card aria-label="Timeline">
      <CardHeader title="Timeline" subtitle="Milestones in date order" />
      <div className="space-y-3 px-4 py-3">
        <Timeline milestones={p.milestones} busy={busy}
          onToggle={(m: Milestone) => run(() => patchMilestone(m.id, { done_on: m.done_on ? null : today }))}
          onRemove={(m: Milestone) => run(() => deleteMilestone(m.id))} />
        <div className="grid gap-2 sm:grid-cols-[1fr_auto_auto] sm:items-end">
          <Field label="Milestone"><Input aria-label="Milestone title" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Servo installed" /></Field>
          <Field label="Due"><Input aria-label="Milestone due date" type="date" value={due} onChange={(e) => setDue(e.target.value)} /></Field>
          <Needs action="projects.edit"><Button disabled={busy || !title.trim() || !due} onClick={() => run(async () => { const d = await addMilestone(p.id, title.trim(), due); setTitle(""); setDue(""); return d; })}>Add milestone</Button></Needs>
        </div>
        {err != null && <ErrorNotice error={err} />}
      </div>
    </Card>
  );
}

function Updates({ p, onSaved }: { p: ProjectDetail; onSaved: (d: ProjectDetail) => void }) {
  const [text, setText] = useState("");
  const [err, setErr] = useState<unknown>(null);
  return (
    <Card aria-label="Updates">
      <CardHeader title="Updates" subtitle="Notes and status changes. An AI draft is only saved when a person saves it." />
      <div className="space-y-3 px-4 py-3">
        <Field label="Add a note"><textarea aria-label="Note" rows={3} value={text} onChange={(e) => setText(e.target.value)}
          className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink focus-visible:outline-2 focus-visible:outline-accent" /></Field>
        <Button disabled={!text.trim()} onClick={async () => { setErr(null); try { onSaved(await addUpdate(p.id, "note", text.trim())); setText(""); } catch (e) { setErr(e); } }}>Save note</Button>
        {err != null && <ErrorNotice error={err} />}
        <ul aria-label="Update history" className="divide-y divide-line">
          {p.updates.map((u) => (
            <li key={u.id} className="py-2 text-sm">
              <p className="text-ink">{u.body}</p>
              <p className="text-xs text-ink-faint">{u.kind.replace("_", " ")} · {u.created_at.slice(0, 10)}{u.ai_drafted && ` · AI draft${u.ai_model ? ` (${u.ai_model})` : ""}, saved by a person`}</p>
            </li>
          ))}
        </ul>
      </div>
    </Card>
  );
}

export function ProjectDetailView({ projectId }: { projectId: string }) {
  const load = useLoad(() => getProject(projectId), [projectId]);
  const [local, setLocal] = useState<ProjectDetail | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const [doneOn, setDoneOn] = useState("");
  const [needsReason, setNeedsReason] = useState(false);
  const [reason, setReason] = useState("");
  const [tab, setTab] = useState<"home" | Layout>("home");
  if (load.error != null) return <ErrorNotice error={load.error} />;
  const p = local ?? load.data;
  if (!p) return <SkeletonRows rows={6} label="Loading project" />;
  const change = async (f: () => Promise<ProjectDetail>) => { setBusy(true); setErr(null); try { setLocal(await f()); setNeedsReason(false); } catch (e) { setErr(e); if ((e as { status?: unknown }).status === 409) setNeedsReason(true); } finally { setBusy(false); } };
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <Badge tone={STATUS_TONE[p.status]}>{STATUS_LABEL[p.status]}</Badge>
        {!PROJECTS_USE_API && <Badge tone="info">Sample data</Badge>}
        <Field label="Status"><Select aria-label="Project status" value={p.status} disabled={busy || p.status === "done"}
          onChange={(e) => { const s = e.target.value as Status; if (s !== "done") void change(() => setStatus(p.id, s)); }}>
          {STATUSES.filter((s) => s !== "done" || p.status === "done").map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}</Select></Field>
        {p.status !== "done" && (
          <>
            <Field label="Finished on" hint="Default today"><Input aria-label="Finished on" type="date" value={doneOn} onChange={(e) => setDoneOn(e.target.value)} /></Field>
            <Button variant="primary" disabled={busy} onClick={() => change(() => setStatus(p.id, "done", doneOn || undefined))}>Mark done and check the result</Button>
            {needsReason && (
              <>
                <Field label="Why is there no measurable result?" hint="At least 10 characters"><Input aria-label="No result reason" maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
                <Button disabled={busy || reason.trim().length < 10} onClick={() => change(() => setStatus(p.id, "done", doneOn || undefined, reason.trim()))}>Close with no measurable result</Button>
              </>
            )}
          </>
        )}
        {p.status === "done" && <Button disabled={busy} onClick={() => change(() => setStatus(p.id, "in_progress"))}>Reopen</Button>}
      </div>
      {err != null && <ErrorNotice error={err} />}
      <div role="tablist" aria-label="Project sections" className="flex flex-wrap gap-2">
        {([["home", "Home"], ["board", "Board"], ["table", "Table"], ["timeline", "Timeline"]] as const).map(([k, label]) => (
          <button key={k} type="button" role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
            className={cx("h-10 rounded-md border px-4 text-sm", tab === k ? "border-accent bg-accent text-white" : "border-line bg-surface text-ink hover:bg-surface-sunken")}>{label}</button>
        ))}
      </div>
      {tab !== "home" && <ProjectBoard key={tab} projectId={p.id} title={p.title} initial={tab} milestones={p.milestones.map((m) => ({ id: m.id, title: m.title, due_date: m.due_date, done_on: m.done_on }))} />}
      {tab === "home" && <ProjectHome p={p} />}
      {tab === "home" && <HealthAndUpdate p={p} />}
      {tab === "home" && <>
      {p.description && <p className="max-w-3xl text-sm text-ink-muted">{p.description}</p>}
      <ProjectEstimateCard projectId={p.id} lineId={p.line_id} machineId={p.machine_ids[0] ?? null} status={p.status} />
      {p.result && <ResultCard lineId={p.line_id} r={p.result} busy={busy} onRecheck={() => change(() => recheckResult(p.id))} />}
      {!p.result && p.status === "done" && <p className="text-sm text-ink-muted">No result saved yet.</p>}
      <div className="grid gap-4 lg:grid-cols-2">
        <Facts p={p} onSaved={setLocal} />
        <Links p={p} onSaved={setLocal} />
        <Timelines p={p} onSaved={setLocal} />
        <Updates p={p} onSaved={setLocal} />
      </div>
      </>}
    </div>
  );
}
