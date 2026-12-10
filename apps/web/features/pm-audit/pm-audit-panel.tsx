"use client";
/** PM audit (brief 156): one table, machine by machine, with the rule flags, the records behind each and a
 *  suggested change. Fixed rules raise every flag (rules.pm_audit); AI may only summarise them in two sentences,
 *  citing flag ids. Nothing is changed automatically: a person edits the PM task or the CMMS. */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, EmptyState, Stat, Table, Td, Th } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getPmAudit, summarisePmAudit } from "./api";
import { EVIDENCE_LABEL, KIND_LABEL, KIND_TONE, auditTiles, completionText, evidenceHref, forMachine } from "./logic";
import type { PmAuditFlag, PmAuditMachine, PmAuditSummary } from "./types";

const enc = encodeURIComponent;

function Flag({ f }: { f: PmAuditFlag }) {
  return (
    <li id={`pm-audit-${f.id}`} className="rounded-md border border-line bg-surface px-3 py-2">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-xs text-ink-faint">{f.id}</span>
        <Badge tone={KIND_TONE[f.kind]}>{KIND_LABEL[f.kind]}</Badge>
        {f.task_title && <span className="text-sm font-medium text-ink">{f.task_title}</span>}
      </div>
      <p className="mt-1 text-sm text-ink">{f.why}</p>
      <p className="mt-1 text-sm text-ink"><span className="text-ink-muted">Suggested change:</span> {f.suggested_change}</p>
      <p className="mt-1 text-xs text-ink-muted">Rule verdict · <span className="font-mono">{f.rule_id}</span> {f.rule}</p>
      <details className="mt-1">
        <summary className="cursor-pointer py-1 text-xs font-medium text-ink-muted hover:text-ink">Records behind it ({f.evidence.length})</summary>
        <ul className="mt-1 space-y-0.5 text-xs text-ink">
          {f.evidence.map((e, i) => {
            const href = evidenceHref(e, f.machine_id);
            const text = <>{e.label}{e.quote && <> · “{e.quote}”</>}</>;
            return (
              <li key={i}>
                <span className="text-ink-faint">{EVIDENCE_LABEL[e.kind]}:</span>{" "}
                {e.at && <span className="tabular-nums text-ink-muted">{e.at.slice(0, 10)} · </span>}
                {href ? <Link className="underline-offset-2 hover:underline" href={href}>{text}</Link> : text}
              </li>
            );
          })}
        </ul>
      </details>
    </li>
  );
}

function OemNote({ m }: { m: PmAuditMachine }) {
  if (!m.oem_checks.length) return null;
  return (
    <ul className="mt-2 space-y-0.5 text-xs text-ink-muted">
      {m.oem_checks.map((c) => (
        <li key={c.task_id}><span className="text-ink">{c.task_title}:</span> {c.message}</li>
      ))}
    </ul>
  );
}

function statusBadge(m: PmAuditMachine) {
  if (m.status === "flagged") return <Badge tone="accent">{m.flags.length} flag{m.flags.length > 1 ? "s" : ""}</Badge>;
  if (m.status === "no_pm") return <Badge tone="neutral">No active PM</Badge>;
  return <Badge tone="success">No flags</Badge>;
}

function MachineRows({ m }: { m: PmAuditMachine }) {
  const [open, setOpen] = useState(m.status === "flagged");
  return (
    <>
      <tr className="align-top">
        <Td>
          <Link className="font-medium hover:underline" href={`/machines/${enc(m.machine_id)}/pm?view=audit`}>{m.machine_name}</Link>
        </Td>
        <Td>{statusBadge(m)}</Td>
        <Td className="tabular-nums">{completionText(m)}</Td>
        <Td>
          <div className="flex flex-wrap gap-1">{m.flags.map((f) => <Badge key={f.id} tone={KIND_TONE[f.kind]}>{f.id} · {KIND_LABEL[f.kind]}</Badge>)}</div>
        </Td>
        <Td className="max-w-[28rem] text-sm">{m.suggested_change ?? <span className="text-ink-faint">None</span>}</Td>
        <Td className="text-right">
          {(m.flags.length > 0 || m.oem_checks.length > 0) && (
            <Button size="sm" variant="ghost" aria-expanded={open} onClick={() => setOpen((o) => !o)}>{open ? "Hide" : "Details"}</Button>
          )}
        </Td>
      </tr>
      {open && (
        <tr>
          <td colSpan={6} className="border-b border-line bg-surface-sunken px-4 py-3">
            {m.flags.length > 0 && <ul className="space-y-2">{m.flags.map((f) => <Flag key={f.id} f={f} />)}</ul>}
            <OemNote m={m} />
          </td>
        </tr>
      )}
    </>
  );
}

function MachineCard({ m }: { m: PmAuditMachine }) {
  return (
    <li className="rounded-lg border border-line bg-surface px-4 py-3">
      <div className="flex items-center justify-between gap-2">
        <Link className="font-medium" href={`/machines/${enc(m.machine_id)}/pm?view=audit`}>{m.machine_name}</Link>
        {statusBadge(m)}
      </div>
      <p className="mt-1 text-sm text-ink-muted">PM completion, 90 days: <span className="tabular-nums text-ink">{completionText(m)}</span></p>
      {m.flags.length > 0 && <ul className="mt-2 space-y-2">{m.flags.map((f) => <Flag key={f.id} f={f} />)}</ul>}
      <OemNote m={m} />
    </li>
  );
}

function SummaryCard({ lineId }: { lineId: string }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [out, setOut] = useState<PmAuditSummary | null>(null);
  const run = async () => {
    setBusy(true); setError(null);
    try { setOut(await summarisePmAudit(lineId)); } catch (e) { setError(e); } finally { setBusy(false); }
  };
  return (
    <Card className="px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-ink">Summary</h3>
          <p className="text-xs text-ink-muted">Two sentences over the flags below. AI explains; the rules raised every flag.</p>
        </div>
        <Button size="sm" onClick={run} disabled={busy}>{busy ? "Summarising…" : out ? "Summarise again" : "Summarise"}</Button>
      </div>
      {error != null && <div className="mt-2"><ErrorNotice error={error} /></div>}
      {out && (out.ai_status === "ok" && out.text ? (
        <div className="mt-2">
          <Badge tone="info">{out.label}</Badge>
          <p className="mt-1 text-sm text-ink">{out.text}</p>
          <p className="mt-1 text-xs text-ink-muted">
            Cites: {out.cites.map((c, i) => (
              <span key={c.id}>{i > 0 && ", "}<a className="font-mono underline-offset-2 hover:underline" href={`#pm-audit-${c.id}`}>{c.id}</a> {c.machine}</span>
            ))}
          </p>
        </div>
      ) : <p className="mt-2 text-sm text-ink-muted">{out.message ?? "No summary."}</p>)}
    </Card>
  );
}

export function PmAuditPanel({ lineId, machineId }: { lineId: string; machineId?: string }) {
  const audit = useLoad(async () => forMachine(await getPmAudit(lineId), machineId), [lineId, machineId]);
  if (audit.error != null) return <ErrorNotice error={audit.error} />;
  if (!audit.data) return <SkeletonRows rows={4} label="Running the PM audit" />;
  const a = audit.data;
  const rows = a.audit.machines;
  if (!rows.length) {
    return <EmptyState title="Nothing to audit yet"
      body="The audit reads each machine's PM tasks, the preventive work orders the CMMS sync brings in, stops and manuals. Add PM tasks or connect the CMMS to fill it." />;
  }
  const anyFlag = rows.some((m) => m.flags.length > 0);
  return (
    <div className="space-y-4">
      {!machineId && (
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          {auditTiles(a).map((t) => <Stat key={t.label} label={t.label} value={t.value} hint={t.hint} tone={t.tone} />)}
        </div>
      )}
      {!machineId && anyFlag && <SummaryCard lineId={lineId} />}
      <div className="hidden md:block">
        <Table>
          <thead>
            <tr><Th>Machine</Th><Th>Status</Th><Th>PM completion · 90 days</Th><Th>Flags</Th><Th>Suggested change</Th><Th><span className="sr-only">Details</span></Th></tr>
          </thead>
          <tbody>{rows.map((m) => <MachineRows key={m.machine_id} m={m} />)}</tbody>
        </Table>
      </div>
      <ul className="space-y-3 md:hidden">{rows.map((m) => <MachineCard key={m.machine_id} m={m} />)}</ul>
      {a.manual_notes.length > 0 && (
        <ul className="text-xs text-ink-muted">{a.manual_notes.map((n) => <li key={n}>{n}</li>)}</ul>
      )}
      <p className="text-xs text-ink-faint">{a.note} Rules {a.audit.policy_version}. {a.audit.source}</p>
    </div>
  );
}
