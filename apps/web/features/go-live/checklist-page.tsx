"use client";
/** Go live (brief 207): one checklist per plant, from "signed up" to the first real downtime number and the first
 *  routed ticket. Each item says done / partly / to do, what is missing and has one button to go there. Fixed rules
 *  decide every status (./checklist.ts). Simulated and sample data are labelled on every item they touch. */
import Link from "next/link";
import { useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, ButtonLink, Card, CardHeader, PageHeader, Stat } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import { getFacts, getLineSignals, getRehearsal, getSampleStep, listChoices, resetSample, runSampleRehearsal, setSampleStep } from "./checklist-api";
import { SAMPLE_STEPS } from "./checklist-mock";
import { buildAfternoon } from "./afternoon";
import { buildChecklist } from "./checklist";
import type { ChecklistItem, GoLiveFacts, ItemStatus, RehearsalReport } from "./checklist-types";
import { StopReasonCoverageCard } from "@/features/stop-reasons/coverage-card";
import { MayRead } from "@/features/access/may-read";

const TONE: Record<ItemStatus, "success" | "accent" | "neutral"> = { done: "success", partial: "accent", todo: "neutral" };
const LABEL: Record<ItemStatus, string> = { done: "Done", partial: "Partly done", todo: "To do" };

function Mark({ s }: { s: ItemStatus }) {
  if (s === "done") return <svg aria-hidden viewBox="0 0 16 16" className="mt-0.5 size-4 shrink-0 fill-none stroke-success stroke-2"><path d="M3.5 8.5l3 3 6-7" /></svg>;
  return <span aria-hidden className={`mt-1 inline-block size-3 shrink-0 rounded-full border-2 ${s === "partial" ? "border-accent-strong bg-accent-strong/30" : "border-line-strong"}`} />;
}

function Row({ i }: { i: ChecklistItem }) {
  return (
    <li data-item={i.key} data-status={i.status} className="flex flex-col gap-3 px-4 py-3 sm:flex-row sm:items-start sm:justify-between">
      <div className="flex min-w-0 items-start gap-3">
        <Mark s={i.status} />
        <div className="min-w-0 space-y-1">
          <p className="flex flex-wrap items-center gap-2 text-sm font-medium text-ink">
            {i.title}
            <Badge tone={TONE[i.status]}>{LABEL[i.status]}</Badge>
            {i.simulated && <Badge tone="info">Simulated</Badge>}
          </p>
          <p className="text-sm text-ink-muted">{i.detail}</p>
          {i.missing && <p className="text-sm text-ink"><span className="font-medium">Missing: </span>{i.missing}</p>}
        </div>
      </div>
      <ButtonLink href={i.action.href} size="sm" variant={i.status === "done" ? "secondary" : "primary"} className="min-h-11 shrink-0 self-start md:min-h-0"
        aria-label={`${i.status === "done" ? "Open" : i.action.label}: ${i.title}`}>{i.status === "done" ? "Open" : i.action.label}</ButtonLink>
    </li>
  );
}

/** Six things that turn green from the plant's own records. Each shows the evidence, what is missing and one button. */
function Afternoon({ facts, reload }: { facts: GoLiveFacts; reload: () => void }) {
  const line = useLoad(() => getLineSignals(facts.line_id), [facts.line_id, facts.signals_live, facts.shifts_with_data]);
  const a = buildAfternoon(facts, line.data ?? null);
  const [checks, setChecks] = useState(0);
  return (
    <Card id="install-afternoon" aria-label="Install in an afternoon" data-testid="afternoon">
      <CardHeader title={`Install in an afternoon: ${a.done} of ${a.total}`}
        subtitle="Plant, lines, people, a healthy connection, the first stop and the baseline. Each turns green from your own records, not from a tick."
        actions={<span className="flex items-center gap-2 print:hidden">
          {checks > 0 && <span role="status" className="text-xs text-ink-muted">Checked just now</span>}
          <Button size="sm" className="min-h-11 md:min-h-0" onClick={() => { setChecks((n) => n + 1); line.reload(); reload(); }}>Check again</Button>
        </span>} />
      <ul className="divide-y divide-line">
        {a.items.map((i) => (
          <li key={i.key} data-afternoon={i.key} data-afternoon-status={i.status} className="flex flex-col gap-3 px-4 py-3 sm:flex-row sm:items-start sm:justify-between">
            <div className="flex min-w-0 items-start gap-3">
              <Mark s={i.status} />
              <div className="min-w-0 space-y-1">
                <p className="flex flex-wrap items-center gap-2 text-sm font-medium text-ink">{i.title}<Badge tone={TONE[i.status]}>{LABEL[i.status]}</Badge>{i.simulated && <Badge tone="info">Simulated</Badge>}</p>
                <p className="text-sm text-ink-muted">{i.evidence}</p>
                {i.missing && <p className="text-sm text-ink"><span className="font-medium">Missing: </span>{i.missing}</p>}
              </div>
            </div>
            <ButtonLink href={i.action.href} size="sm" variant={i.status === "done" ? "secondary" : "primary"} className="min-h-11 shrink-0 self-start md:min-h-0"
              aria-label={`${i.status === "done" ? "Open" : i.action.label}: ${i.title}`}>{i.status === "done" ? "Open" : i.action.label}</ButtonLink>
          </li>))}
      </ul>
    </Card>
  );
}

function Rehearsal({ plantId, reload, report }: { plantId: string; reload: () => void; report: RehearsalReport | null }) {
  return (
    <Card id="rehearsal" aria-label="Rehearsal">
      <CardHeader title="Rehearsal: one simulated shift"
        subtitle="Run it before connecting real equipment. It plays a shift on this line&apos;s own stations and tags, so a wrong mapping shows up here, not on the floor."
        actions={<Badge tone="info">Simulated</Badge>} />
      {report ? (
        <div className="space-y-3 px-4 py-3">
          <p className="text-sm font-medium text-danger" role="note">{report.label}</p>
          <p className="text-sm text-ink" data-testid="rehearsal-summary">
            {report.passed} of {report.total} checks passed · simulated shift of {report.shift.hours} h: {report.shift.stops} stops, {report.shift.downtime_minutes} min downtime, {report.shift.good_count.toLocaleString("en-US")} good parts.
          </p>
          <ul className="divide-y divide-line rounded-md border border-line" aria-label="Stations">
            {report.stations.map((s) => (
              <li key={s.name} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-sm">
                <span className="text-ink">{s.name} <span className="text-ink-muted">({s.tags} tags)</span></span>
                <span className={s.ok ? "text-ink-muted" : "font-medium text-danger"}><span className="sr-only">{s.ok ? "Pass: " : "Fail: "}</span>{s.detail}</span>
              </li>
            ))}
          </ul>
          <ul className="space-y-1" aria-label="Checks">
            {report.checks.map((c) => (
              <li key={c.name} className="text-sm"><Badge tone={c.ok ? "success" : "danger"}>{c.ok ? "Pass" : "Fail"}</Badge> <span className="text-ink">{c.name}</span> <span className="text-ink-muted">· {c.detail}</span></li>
            ))}
          </ul>
          <p className="text-xs text-ink-faint">A pass means the readings match what the simulator did. It says nothing about the plant&apos;s own network, PLC program or tag names. Generated {report.generated_at.slice(0, 16).replace("T", " ")} UTC.</p>
        </div>
      ) : (
        <div className="space-y-3 px-4 py-3 text-sm text-ink-muted">
          <p>No rehearsal has been run for this plant yet.</p>
          {API_CONFIGURED ? (
            <p>On a laptop that can reach the API, run <code className="rounded bg-surface-sunken px-1 font-mono text-xs">python -m plantsim rehearse --api $API_URL --plant {plantId}</code>. It reads the plant&apos;s own line setup and uploads the report here. It never writes to a PLC, MES or CMMS.</p>
          ) : <Button size="sm" variant="primary" className="min-h-11 md:min-h-0" onClick={() => { runSampleRehearsal(); reload(); }}>Run the rehearsal (sample)</Button>}
        </div>
      )}
    </Card>
  );
}

export function GoLivePage() {
  const [picked, setPicked] = useState<string | null>(null);
  const [step, setStep] = useState(0);
  const choices = useLoad(listChoices, []);
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { setStep(getSampleStep()); }, []);
  const plantId = picked ?? choices.data?.[0]?.id ?? null;
  const facts = useLoad(() => (plantId ? getFacts(plantId) : Promise.resolve(null)), [plantId, step]);
  const rehearsal = useLoad(() => (plantId ? getRehearsal(plantId) : Promise.resolve(null)), [plantId, step]);

  const sample = !API_CONFIGURED;
  const f = facts.data;
  const list = f ? buildChecklist(f) : null;
  const advance = (n: number) => { setSampleStep(n); setStep(n); };

  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Data & setup" title="Go live"
        description="From signed up to the first real downtime number and the first routed ticket, in one day. Every status comes from your plant's own data."
        actions={<div className="flex flex-wrap items-center gap-2 print:hidden">
          {sample && <Badge tone="info">Sample data</Badge>}
          {(choices.data?.length ?? 0) > 1 && (
            <select aria-label="Plant" className="min-h-11 rounded-md border border-line bg-surface px-2 text-sm md:min-h-0" value={plantId ?? ""} onChange={(e) => setPicked(e.target.value)}>
              {choices.data!.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          )}
          <ButtonLink href="/go-live/pilot-ready" size="sm" className="min-h-11 md:min-h-0">Pilot ready</ButtonLink>
          <ButtonLink href="/go-live/timeline" size="sm" className="min-h-11 md:min-h-0">Day-one timeline</ButtonLink>
        </div>} />
      {(choices.error || facts.error) ? <ErrorNotice error={choices.error ?? facts.error} />
        : !list || !f ? <SkeletonRows rows={6} />
        : (
          <>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <Stat label="Done" value={`${list.done} of ${list.total}`} tone={list.allDone ? undefined : "accent"} />
              <Stat label="Status" value={list.live ? "Live" : list.allDone ? "Rehearsal only" : "Setting up"}
                hint={list.allDone && !list.live ? "All green, but on simulated data" : list.next ? `Next: ${list.next.title}` : undefined} />
              <Stat label="Shifts of data" value={f.shifts_with_data} hint={list.trust.label} />
              <Stat label="First downtime" value={f.first_downtime_minutes == null ? "Not yet" : `${f.first_downtime_minutes} min`}
                hint={f.first_downtime_minutes == null ? "Appears after a shift of data" : [f.downtime_source, list.trust.label].filter(Boolean).join(" · ")} tone={f.first_downtime_minutes != null && list.trust.level !== "trusted" ? "accent" : undefined} />
            </div>
            {f.first_downtime_minutes != null && list.trust.level !== "trusted" && (
              <p role="note" data-testid="trust-note" className="rounded-md border border-line bg-surface-sunken px-3 py-2 text-sm text-ink">
                <span className="font-medium">{list.trust.label}.</span> Check it against what the floor remembers before anyone quotes it. It is trusted after {5} shifts of data.
              </p>
            )}
            {list.allDone && !list.live && (
              <p role="status" className="rounded-md border border-line bg-surface-sunken px-3 py-2 text-sm text-ink" data-testid="rehearsal-only">
                All ten items are green, but the readings are simulated. This is a rehearsal. Connect real equipment (read-only) to go live.
              </p>
            )}
            {f.line_id && <StopReasonCoverageCard lineId={f.line_id} />}
            <Afternoon facts={f} reload={facts.reload} />
            <Card aria-label="Checklist">
              <CardHeader title="Checklist" subtitle="Each item is done, partly done or to do, from real records. One button takes you where to fix it."
                actions={sample ? <div className="flex items-center gap-2 print:hidden">
                  <Button size="sm" variant="primary" className="min-h-11 md:min-h-0" disabled={step >= SAMPLE_STEPS} onClick={() => advance(step + 1)}>Simulate next step</Button>
                  <Button size="sm" className="min-h-11 md:min-h-0" onClick={() => { resetSample(); setStep(0); rehearsal.reload(); }}>Start over</Button>
                </div> : undefined} />
              <ul className="divide-y divide-line">{list.items.map((i) => <Row key={i.key} i={i} />)}</ul>
            </Card>
            <Rehearsal plantId={f.plant_id} report={rehearsal.data ?? null} reload={rehearsal.reload} />
            <p className="text-xs text-ink-faint">
              Read-only: nothing here writes to a PLC, MES or CMMS. <Link href="/go-live/timeline" className="underline">Day-one timeline</Link><MayRead read="/admin/doctor"> · <Link href="/admin/go-live" className="underline">Platform doctor</Link></MayRead>
            </p>
          </>
        )}
    </div>
  );
}
