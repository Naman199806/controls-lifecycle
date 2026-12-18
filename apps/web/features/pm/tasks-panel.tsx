"use client";
/** PM tasks of the line: the review queue (AI suggestions read from manuals, each citing its page and quote),
 *  then the active tasks. Tasks come from the CMMS sync, a CSV, a manual or a person; nothing is written back. */
import Link from "next/link";
import { useRef, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { optimistic } from "@/lib/api/optimistic";
import { Badge, Button, Card, CardHeader, EmptyState, Input, Table, Td, Th } from "@/components/ui/primitives";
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

function TaskTable({ tasks }: { tasks: PmTask[] }) {
  return (
    <>
      <div className="hidden md:block">
        <Table>
          <thead><tr><Th>Machine</Th><Th>Task</Th><Th>Kind</Th><Th>Interval</Th><Th>Fault codes</Th><Th>Source</Th><Th>CMMS id</Th></tr></thead>
          <tbody>
            {tasks.map((t) => (
              <tr key={t.id}>
                <Td className="whitespace-nowrap">{t.machine_name}</Td>
                <Td className="font-medium">{t.title}</Td>
                <Td>{KIND_LABEL[t.kind]}</Td>
                <Td className="whitespace-nowrap tabular-nums">{interval(t.interval_days, t.interval_hours)}</Td>
                <Td className="font-mono text-xs">{t.fault_codes.length ? t.fault_codes.join(", ") : <span className="font-sans text-ink-faint">whole machine</span>}</Td>
                <Td>{SOURCE_LABEL[t.source]}</Td>
                <Td className="font-mono text-xs">{t.external_id?.startsWith("desc:") ? "—" : t.external_id ?? "—"}</Td>
              </tr>
            ))}
          </tbody>
        </Table>
      </div>
      <ul className="space-y-2 md:hidden">
        {tasks.map((t) => (
          <li key={t.id} className="rounded-lg border border-line bg-surface px-4 py-3">
            <div className="text-sm font-medium text-ink">{t.title}</div>
            <div className="text-xs text-ink-muted">{t.machine_name} · {KIND_LABEL[t.kind]} · {interval(t.interval_days, t.interval_hours)}</div>
            <div className="mt-1 text-xs text-ink-faint">{SOURCE_LABEL[t.source]}{t.external_id && !t.external_id.startsWith("desc:") && <> · <span className="font-mono">{t.external_id}</span></>}</div>
          </li>
        ))}
      </ul>
    </>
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
  const run = async (fn: () => Promise<{ created: number; updated: number; rejected: { row: number; reason: string }[] }>) => {
    setBusy(true); setError(null); setMsg(null);
    try {
      const r = await fn();
      setMsg(`${r.created} added, ${r.updated} updated${r.rejected.length ? `, ${r.rejected.length} rows skipped (${r.rejected.slice(0, 3).map((x) => `row ${x.row}: ${x.reason}`).join("; ")})` : ""}.`);
      onImported();
    } catch (e) { setError(e); } finally { setBusy(false); }
  };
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
              onChange={(e) => { const f = e.target.files?.[0]; if (f) run(() => importTasksCsv(lineId, f)); e.target.value = ""; }} />
            <Button size="sm" disabled={busy} onClick={() => file.current?.click()}>Import CSV</Button>
            <Button size="sm" disabled={busy} onClick={() => run(() => tasksFromCmms(lineId))}>Read from CMMS sync</Button>
          </div>
        </div>
        <div className="px-4 py-3">
          {msg && <p className="mb-3 text-sm text-ink-muted" role="status">{msg}</p>}
          {error != null && <ErrorNotice className="mb-3" error={error} />}
          {g.active.length === 0 ? (
            <EmptyState title="No PM tasks on this line"
              body="Import a CSV (machine, title, kind, interval_days, fault_codes, task_id) or read them from the CMMS sync." />
          ) : <TaskTable tasks={g.active} />}
          {g.other.length > 0 && <p className="mt-3 text-xs text-ink-faint">{g.other.length} rejected or retired tasks are kept for the record.</p>}
        </div>
      </Card>
    </div>
  );
}
