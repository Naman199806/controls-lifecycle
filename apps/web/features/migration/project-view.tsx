"use client";
/** One migration project: phase, next step, counts per entity, open issues, the data step, parallel run,
 *  the optional cut-over checklist and the step log. Read only toward the source system in every phase. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Stat, Table, Td, Th } from "@/components/ui/primitives";
import { saveCutover, setPhase } from "./center-api";
import {
  entityLabel, ISSUE_LABEL, MOVE_FIRST, nextAction, STAYS_IN_SOURCE, stepTitle,
} from "./center-logic";
import { PHASES } from "./center-mock";
import type { DryRunReport, MigrationProgress, MigrationProject, MigrationStep, Reconciliation } from "./center-types";
import { DataStep, ReconciliationView, ReportView } from "./data-step";
import { PhaseBar } from "./phase-bar";

const STATUS_TONE = { done: "success", warning: "accent", failed: "danger" } as const;

export function ProjectView({ progress, steps, onChanged }:
  { progress: MigrationProgress; steps: MigrationStep[]; onChanged: () => void }) {
  const p = progress.project;
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const i = PHASES.indexOf(p.phase);
  const next = PHASES[i + 1];
  const prev = PHASES[i - 1];

  async function move(phase: (typeof PHASES)[number]) {
    setBusy(true);
    setError(null);
    try { await setPhase(p.id, phase); onChanged(); } catch (e) { setError(e); } finally { setBusy(false); }
  }

  const lastDry = progress.latest_steps.find((s) => s.kind === "dry_run" && s.status !== "failed");
  const lastResync = progress.latest_steps.find((s) => s.kind === "resync" && s.status !== "failed");
  const nextLabel = progress.phases.find((x) => x.key === next)?.label;

  return (
    <div className="space-y-4">
      <Card className="px-4 py-3">
        <PhaseBar phases={progress.phases} />
        <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-ink"><span className="font-medium">Next: </span>{nextAction(progress)}</p>
          <div className="flex gap-2">
            {prev && <Button size="sm" variant="ghost" disabled={busy} onClick={() => move(prev)}>Back a phase</Button>}
            {next && <Button size="sm" variant="primary" disabled={busy} onClick={() => move(next)}>Move to {nextLabel}</Button>}
          </div>
        </div>
        {error != null && <div className="mt-2"><ErrorNotice error={error} /></div>}
      </Card>

      <section aria-label="Data counts" className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {Object.keys(progress.counts).length === 0
          ? <Stat label="Imported so far" value="0" hint="Dry runs write nothing; counts appear after the first import" />
          : Object.entries(progress.counts).map(([entity, c]) => (
            <Stat key={entity} label={entityLabel(entity)} value={String(c.valid_rows ?? 0)}
              hint={`${Number(c.created ?? 0)} new · ${Number(c.updated ?? 0)} updated · ${Number(c.rejected ?? 0)} rejected`} />
          ))}
        <Stat label="Open issues" value={String(progress.open_issues.reduce((n, x) => n + x.count, 0))}
          tone={progress.open_issues.length ? "danger" : undefined} hint="Rows to fix in the source or map again" />
      </section>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <div className="space-y-4">
          <DataStep project={p} onChanged={onChanged} />
          {lastDry && (
            <Card>
              <CardHeader title="Latest dry run" subtitle={`${lastDry.filename ?? ""} · ${new Date(lastDry.created_at).toLocaleString()}`} />
              <div className="px-4 py-3"><ReportView report={lastDry.report as unknown as DryRunReport} title="Dry run" /></div>
            </Card>
          )}
        </div>
        <div className="space-y-4">
          <Card>
            <CardHeader title="Open issues" subtitle="From the latest dry run, import or re-sync of each kind of data" />
            {progress.open_issues.length === 0
              ? <p className="px-4 py-3 text-sm text-ink-muted">None open.</p>
              : (
                <ul className="divide-y divide-line">
                  {progress.open_issues.map((x) => (
                    <li key={`${x.entity}-${x.kind}`} className="flex items-center justify-between gap-2 px-4 py-2 text-sm">
                      <span>{ISSUE_LABEL[x.kind]} <span className="text-ink-muted">· {entityLabel(x.entity)}</span></span>
                      <Badge tone="danger">{x.count}</Badge>
                    </li>
                  ))}
                </ul>
              )}
          </Card>
          <Card>
            <CardHeader title="Parallel run" subtitle={`${p.source_label} stays the system of record. Nothing is written back or deleted.`} />
            <div className="space-y-2 px-4 py-3 text-sm">
              <p className="text-ink-muted">{progress.resync_how}</p>
              {lastResync
                ? <ReconciliationView label={`Last re-sync · ${entityLabel(lastResync.entity)}`}
                    rec={(lastResync.report.after ?? lastResync.report.before) as unknown as Reconciliation} />
                : <p className="text-ink-faint">No re-sync yet.</p>}
            </div>
          </Card>
          <CutoverCard project={p} onChanged={onChanged} />
        </div>
      </div>

      <Card>
        <CardHeader title="Step log" subtitle="Every map, dry run, import, re-sync and phase change, with its report" />
        {steps.length === 0
          ? <div className="p-4"><EmptyState title="No steps yet" body="Upload an export above and run a dry run. Nothing is written." /></div>
          : (
            <Table>
              <thead><tr><Th>When</Th><Th>Step</Th><Th className="hidden md:table-cell">File</Th><Th>Status</Th></tr></thead>
              <tbody>
                {steps.map((s) => (
                  <tr key={s.id}>
                    <Td className="whitespace-nowrap text-xs text-ink-muted">{new Date(s.created_at).toLocaleString()}</Td>
                    <Td>{stepTitle(s)}</Td>
                    <Td className="hidden font-mono text-xs md:table-cell">{s.filename ?? ""}</Td>
                    <Td><Badge tone={STATUS_TONE[s.status]}>{s.status}</Badge></Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
      </Card>
    </div>
  );
}

function CutoverCard({ project, onChanged }: { project: MigrationProject; onChanged: () => void }) {
  const c = project.cutover as { move_first?: string[]; stays_in_source?: string[]; notes?: string; signed_off_at?: string };
  const [move, setMove] = useState<string[]>(c.move_first ?? []);
  const [stays, setStays] = useState<string[]>(c.stays_in_source ?? ["work_order_execution"]);
  const [notes, setNotes] = useState(c.notes ?? "");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const canSign = project.phase === "cutover";
  const toggle = (list: string[], key: string) => (list.includes(key) ? list.filter((x) => x !== key) : [...list, key]);

  async function save(sign: boolean) {
    setBusy(true);
    setError(null);
    try {
      await saveCutover(project.id, { move_first: move, stays_in_source: stays, notes, sign_off: sign });
      onChanged();
    } catch (e) { setError(e); } finally { setBusy(false); }
  }

  return (
    <Card>
      <CardHeader title="Cut-over checklist (optional)"
        subtitle="Your decision, any time. Work order execution can stay in your CMMS." />
      <div className="space-y-3 px-4 py-3 text-sm">
        <fieldset>
          <legend className="mb-1 text-xs font-medium text-ink">Move to Racklore first</legend>
          <div className="flex flex-wrap gap-x-4">
            {MOVE_FIRST.map((o) => (
              <label key={o.key} className="inline-flex min-h-10 items-center gap-2">
                <input type="checkbox" className="accent-accent" checked={move.includes(o.key)} onChange={() => setMove(toggle(move, o.key))} />{o.label}
              </label>
            ))}
          </div>
        </fieldset>
        <fieldset>
          <legend className="mb-1 text-xs font-medium text-ink">Stays in {project.source_label}</legend>
          <div className="flex flex-wrap gap-x-4">
            {STAYS_IN_SOURCE.map((o) => (
              <label key={o.key} className="inline-flex min-h-10 items-center gap-2">
                <input type="checkbox" className="accent-accent" checked={stays.includes(o.key)} onChange={() => setStays(toggle(stays, o.key))} />{o.label}
              </label>
            ))}
          </div>
        </fieldset>
        <Field label="Notes">
          <textarea value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={2000} rows={2}
            className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink focus:border-accent focus:outline-none" />
        </Field>
        {c.signed_off_at && <Badge tone="success">Signed off {new Date(c.signed_off_at).toLocaleDateString()}</Badge>}
        <div className="flex flex-wrap gap-2">
          <Button size="sm" disabled={busy} onClick={() => save(false)}>Save checklist</Button>
          <Button size="sm" variant="primary" disabled={busy || !canSign}
            title={canSign ? undefined : "Sign-off is in the cut-over phase"} onClick={() => save(true)}>Sign off</Button>
        </div>
        {error != null && <ErrorNotice error={error} />}
      </div>
    </Card>
  );
}
