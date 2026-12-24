"use client";
/** PM tasks of the line: the review queue (AI suggestions read from manuals, each citing its page and quote),
 *  then the active tasks. Tasks come from the CMMS sync, a CSV, a manual or a person; nothing is written back. */
import Link from "next/link";
import { useMemo, useRef, useState } from "react";
import { DataTable, type Column } from "@/components/ui/data-table";
import { ErrorNotice } from "@/components/ui/error-notice";
import { optimistic } from "@/lib/api/optimistic";
import { Badge, Button, Card, CardHeader, EmptyState, Input } from "@/components/ui/primitives";
import { PasteButton, PmBulkBar } from "@/features/bulk/bulk-bars";
import { CopyLineDialog } from "@/features/bulk/copy-line";
import { listMachines } from "@/features/plants/api";
import { useLoad } from "@/features/plants/use-load";
import { NameQuestions } from "@/features/add-files/name-questions";
import { useHandoff } from "@/features/add-files/use-handoff";
import { importTasksCsv, reviewTask, tasksFromCmms } from "./api";
import { KIND_LABEL, SOURCE_LABEL, interval, tasksByStatus } from "./logic";
import type { PmTask } from "./types";

function Suggestion({ t, failure, onReview }: { t: PmTask; failure?: string; onReview: (t: PmTask, accept: boolean, reason?: string) => void }) {
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  // The task leaves the queue at once; a refusal brings it back here with `failure` beside the buttons (brief 260).
  const run = (accept: boolean) => onReview(t, accept, accept ? undefined : reason.trim());
  const c = t.citation;
  return (
    <li className="rounded-lg border border-line bg-surface px-4 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone="info">{t.label ?? "AI suggestion · needs review"}</Badge>
        <span className="text-xs text-ink-muted">{t.machine_name}</span>
      </div>
      <h3 className="mt-1 text-sm font-semibold text-ink">{t.title}</h3>
      <p className="text-sm text-ink-muted">{KIND_LABEL[t.kind]} · {interval(t.interval_days, t.interval_hours)}
        {t.failure_mode && <> · guards against {t.failure_mode}</>}</p>
      {c?.quote && (
        <blockquote className="mt-2 border-l-2 border-line-strong pl-3 text-sm text-ink">
          “{c.quote}”
          <footer className="mt-0.5 text-xs text-ink-faint">
            Manual page {c.page}, line {c.line}
            {c.document_id && <> · <Link className="underline" href={`/machines/${encodeURIComponent(t.machine_id)}/manuals`}>open the manual</Link></>}
          </footer>
        </blockquote>
      )}
      <div className="mt-3 flex flex-wrap items-end gap-2">
        {!rejecting ? (
          <>
            <Button size="sm" variant="primary" onClick={() => run(true)}>Accept task</Button>
            <Button size="sm" onClick={() => setRejecting(true)}>Reject</Button>
          </>
        ) : (
          <>
            <label className="sr-only" htmlFor={`rej-${t.id}`}>Why reject</label>
            <Input id={`rej-${t.id}`} className="h-10 min-w-0 flex-1 md:h-9" placeholder="Why reject (required)"
              value={reason} onChange={(e) => setReason(e.target.value)} maxLength={1000} />
            <Button size="sm" variant="danger" disabled={!reason.trim()} onClick={() => run(false)}>Reject</Button>
            <Button size="sm" variant="ghost" onClick={() => setRejecting(false)}>Cancel</Button>
          </>
        )}
      </div>
      {failure && <p role="alert" className="mt-2 text-sm text-danger">{failure} The task is back in the queue.</p>}
    </li>
  );
}

function TaskTable({ tasks, lineId, onChanged }: { tasks: PmTask[]; lineId: string; onChanged: () => void }) {
  const columns = useMemo<Column<PmTask>[]>(() => [
    { id: "machine", header: "Machine", value: (t) => t.machine_name ?? "", filter: "select", pinned: true, phone: 2 },
    { id: "task", header: "Task", value: (t) => t.title, phone: 1 },
    { id: "kind", header: "Kind", value: (t) => KIND_LABEL[t.kind], filter: "select" },
    { id: "interval", header: "Interval", value: (t) => interval(t.interval_days, t.interval_hours), sortValue: (t) => t.interval_days ?? (t.interval_hours ? t.interval_hours / 24 : 1e9), phone: 3 },
    { id: "owner", header: "Owner", value: (t) => t.owner?.name ?? "", filter: "select", cell: (t) => t.owner?.name ?? <span className="text-ink-faint">nobody yet</span> },
    { id: "codes", header: "Fault codes", value: (t) => t.fault_codes.join(", "), cell: (t) => t.fault_codes.length ? <span className="font-mono text-xs">{t.fault_codes.join(", ")}</span> : <span className="text-ink-faint">whole machine</span>, defaultHidden: true },
    { id: "source", header: "Source", value: (t) => SOURCE_LABEL[t.source], filter: "select", defaultHidden: true },
    { id: "cmms", header: "CMMS id", value: (t) => (t.external_id?.startsWith("desc:") ? "" : t.external_id ?? ""), defaultHidden: true },
  ], []);
  return (
    <DataTable<PmTask> tableId="pm-tasks" label="PM tasks" noun={{ one: "PM task", many: "PM tasks" }} columns={columns} rows={tasks} rowId={(t) => t.id}
      csvName={`pm-tasks-${lineId}`} selectable chrome="table" maxHeightClass="max-h-96"
      bulkBar={(ids) => <PmBulkBar lineId={lineId} ids={ids} onDone={onChanged} />} />
  );
}

export function TasksPanel({ lineId, tasks, onChange, onImported }: {
  lineId: string; tasks: PmTask[]; onChange: (t: PmTask) => void; onImported: () => void;
}) {
  const g = tasksByStatus(tasks);
  const file = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [failed, setFailed] = useState<Record<string, string>>({});
  const [unknown, setUnknown] = useState<{ file: File; names: string[] } | null>(null);
  /** Accept or reject shows at once; a refusal puts the task back in the queue with the reason. */
  const review = async (t: PmTask, accept: boolean, reason?: string) => {
    setFailed((f) => Object.fromEntries(Object.entries(f).filter(([id]) => id !== t.id)));
    const r = await optimistic({
      apply: () => onChange({ ...t, status: accept ? "active" : "rejected", review_reason: reason ?? null, label: null, reviewed_at: new Date().toISOString() }),
      rollback: () => onChange(t),
      commit: () => reviewTask(t.id, accept, reason),
      reconcile: onChange,
    });
    if (!r.ok) setFailed((f) => ({ ...f, [t.id]: r.error }));
  };
  const [copying, setCopying] = useState(false);
  const machines = useLoad(async () => (await listMachines(lineId)).map((m) => m.name), [lineId]);
  const run = async (fn: () => Promise<{ created: number; updated: number; rejected: { row: number; reason: string; unknown_machine?: string | null }[] }>, from?: File) => {
    setBusy(true); setError(null); setMsg(null);
    try {
      const r = await fn();
      setMsg(`${r.created} added, ${r.updated} updated${r.rejected.length ? `, ${r.rejected.length} rows skipped (${r.rejected.slice(0, 3).map((x) => `row ${x.row}: ${x.reason}`).join("; ")})` : ""}.`);
      const names = [...new Set(r.rejected.map((x) => x.unknown_machine).filter((v): v is string => !!v))];
      setUnknown(from && names.length ? { file: from, names } : null);
      onImported();
    } catch (e) { setError(e); } finally { setBusy(false); }
  };
  const importCsv = (f: File) => void run(() => importTasksCsv(lineId, f), f);
  useHandoff("pm_tasks", importCsv);
  return (
    <div className="space-y-4">
      {g.suggested.length > 0 && (
        <Card>
          <CardHeader title={`Review queue · ${g.suggested.length}`}
            subtitle="Read from OEM manuals by AI. Check the quoted line, then accept or reject each task." />
          <ul className="space-y-3 px-4 py-3">{g.suggested.map((t) => <Suggestion key={t.id} t={t} failure={failed[t.id]} onReview={review} />)}</ul>
        </Card>
      )}
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-4 py-3">
          <div>
            <h2 className="text-sm font-semibold text-ink">PM tasks · {g.active.length}</h2>
            <p className="text-xs text-ink-muted">From the CMMS sync, a CSV export, manuals or added here. Read-only toward the CMMS.</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <input ref={file} type="file" accept=".csv,text/csv" className="sr-only" aria-label="PM task CSV"
              onChange={(e) => { const f = e.target.files?.[0]; if (f) importCsv(f); e.target.value = ""; }} />
            <PasteButton target="pm" scopeId={lineId} machines={machines.data ?? []} onDone={onImported} label="Paste from Excel" />
            <Button size="sm" disabled={busy} onClick={() => setCopying(true)}>Copy plan to another line…</Button>
            <Button size="sm" disabled={busy} onClick={() => file.current?.click()}>Import CSV</Button>
            <Button size="sm" disabled={busy} onClick={() => run(() => tasksFromCmms(lineId))}>Read from CMMS sync</Button>
          </div>
        </div>
        <div className="px-4 py-3">
          {msg && <p className="mb-3 text-sm text-ink-muted" role="status">{msg}</p>}
          {error != null && <ErrorNotice className="mb-3" error={error} />}
          {unknown && <div className="mb-3"><NameQuestions kind="machine" names={unknown.names} lineId={lineId} onAnswered={() => importCsv(unknown.file)} /></div>}
          {g.active.length === 0 ? (
            <EmptyState title="No PM tasks on this line"
              body="Import a CSV (machine, title, kind, interval_days, fault_codes, task_id) or read them from the CMMS sync." />
          ) : <TaskTable tasks={g.active} lineId={lineId} onChanged={onImported} />}
          {g.other.length > 0 && <p className="mt-3 text-xs text-ink-faint">{g.other.length} rejected or retired tasks are kept for the record.</p>}
        </div>
      </Card>
      {copying && <CopyLineDialog open onOpenChange={setCopying} fromLineId={lineId} onDone={onImported} />}
    </div>
  );
}
