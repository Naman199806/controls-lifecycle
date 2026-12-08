"use client";
import { useState } from "react";
import { Badge, Button, Card, CardHeader, Input, cx } from "@/components/ui/primitives";
import { API_CONFIGURED } from "@/lib/api";
import { OFFLINE_CHECK, downloadPdf, saveReport, setReportStatus } from "./api";
import { CheckPanel } from "./check-panel";
import { DisciplineCard } from "./discipline-card";
import {
  KIND_LABEL, STATUS_LABEL, blockingCount, contentOf, disciplineDone, formatUtc, recurrenceText, sameContent,
  statusActions, type Content, type StatusAction,
} from "./logic";
import { RootCauseTools } from "./root-cause-tools";
import type { ProblemReport } from "./types";

type Tab = "disciplines" | "rca" | "history";
const STATUS_TONE = { draft: "neutral", in_review: "info", approved: "success" } as const;

function History({ r }: { r: ProblemReport }) {
  const items = r.history ?? [];
  const approvedVersions = items.filter((h) => h.to_status === "approved").map((h) => h.version);
  return (
    <Card>
      <CardHeader title="History and versions" subtitle="Every status change is kept; each approved version stays available as a PDF." />
      <ol className="divide-y divide-line">
        {items.map((h, i) => (
          <li key={i} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-sm">
            <span>
              <span className="font-mono text-xs text-ink-muted">v{h.version}</span>{" "}
              {h.from_status ? `${STATUS_LABEL[h.from_status]} → ${STATUS_LABEL[h.to_status]}` : "Created as draft"}
              {h.reason && <span className="text-ink-muted"> · “{h.reason}”</span>}
            </span>
            <span className="text-xs tabular-nums text-ink-muted">{formatUtc(h.changed_at)}</span>
          </li>
        ))}
        {items.length === 0 && <li className="px-4 py-3 text-sm text-ink-muted">No history yet.</li>}
      </ol>
      {approvedVersions.length > 0 && (
        <div className="flex flex-wrap gap-2 border-t border-line px-4 py-3">
          {approvedVersions.map((v) => (
            <Button key={v} size="sm" variant="ghost" onClick={() => downloadPdf(r, v).catch((e) => alert((e as Error).message))}>PDF of approved v{v}</Button>
          ))}
        </div>
      )}
    </Card>
  );
}

/** A 3D or 8D: header and review actions, the disciplines, the root cause tools and the history. The rule check on
 *  the right is the API's (rules.problem_solving); AI-drafted lines are marked until a person edits them. */
export function ReportView({ report, onChange, onStartEightD }: {
  report: ProblemReport; onChange: (r: ProblemReport) => void; onStartEightD?: () => void;
}) {
  const [content, setContent] = useState<Content>(() => contentOf(report));
  const [tab, setTab] = useState<Tab>("disciplines");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [pending, setPending] = useState<StatusAction | null>(null);
  const [reason, setReason] = useState("");
  const [edited, setEdited] = useState(false);
  const [base, setBase] = useState(report);
  if (base !== report) { setBase(report); setContent(contentOf(report)); }   // a saved or changed report resets the edit copy

  const r = report;
  const editable = r.status === "draft";
  const dirty = !sameContent(content, contentOf(r));
  const rec = recurrenceText(r);
  const blocking = blockingCount(r);

  async function run(fn: () => Promise<ProblemReport>, done?: string) {
    setBusy(true); setError(null); setNotice(null);
    try {
      const next = await fn();
      onChange(next);
      setPending(null); setReason("");
      if (done) setNotice(done);
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  async function changeStatus(a: StatusAction) {
    if (a.needsReason && !reason.trim()) { setPending(a); return; }
    await run(async () => {
      if (dirty && editable) await saveReport(r.id, content);
      return setReportStatus(r.id, a.to, reason.trim() || undefined);
    }, a.to === "approved" ? "Approved. The root cause is now confirmed knowledge for this machine." : undefined);
  }

  async function copyLink() {
    const url = typeof window !== "undefined" ? new URL(r.share_path, window.location.origin).toString() : r.share_path;
    try { await navigator.clipboard.writeText(url); setNotice("Link copied. People in your company can open it after signing in."); }
    catch { setNotice(url); }
  }

  return (
    <div className="space-y-4">
      <Card>
        <div className="flex flex-wrap items-start justify-between gap-3 px-4 py-3">
          <div className="min-w-0 flex-1 space-y-1.5">
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge tone="accent">{KIND_LABEL[r.kind]}</Badge>
              <Badge tone={STATUS_TONE[r.status]}>{STATUS_LABEL[r.status]}</Badge>
              <span className="font-mono text-xs text-ink-muted">v{r.version}</span>
              {r.draft.ai_status === "ok" && <span className="text-xs text-ink-faint">{r.draft.label}</span>}
              {r.draft.ai_status !== "ok" && r.draft.message && <span className="text-xs text-ink-faint">{r.draft.message}</span>}
            </div>
            {editable
              ? <Input aria-label="Report title" value={content.title} onChange={(e) => { setContent({ ...content, title: e.target.value }); setEdited(true); }} className="max-w-xl text-base font-semibold" />
              : <h2 className="text-base font-semibold text-ink">{r.title}</h2>}
            <p className="text-xs text-ink-muted">
              {[r.machine_name, r.fault_code && `fault code ${r.fault_code}`, r.started_at && `started ${formatUtc(r.started_at)}`].filter(Boolean).join(" · ")}
              {r.status === "approved" && r.approved_at && ` · approved ${formatUtc(r.approved_at)}`}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {editable && <Button variant="secondary" disabled={!dirty || busy} onClick={() => run(() => saveReport(r.id, content), "Saved. The rule check is updated.")}>{dirty ? "Save" : "Saved"}</Button>}
            {statusActions(r).map((a) => (
              <Button key={a.to} variant={a.variant} disabled={busy || (a.to !== "draft" && blocking > 0 && !dirty)}
                title={a.to !== "draft" && blocking > 0 ? "Fix the items in the rule check first" : undefined}
                onClick={() => changeStatus(a)}>{a.label}</Button>
            ))}
            <Button variant="ghost" onClick={() => downloadPdf(r).catch((e) => setError((e as Error).message))}>PDF</Button>
            <Button variant="ghost" onClick={copyLink}>Copy link</Button>
          </div>
        </div>
        {pending && (
          <div className="flex flex-wrap items-center gap-2 border-t border-line bg-surface-sunken px-4 py-3">
            <Input aria-label="Why" autoFocus placeholder={pending.to === "draft" && r.status === "approved" ? "Why reopen (new evidence, recurrence…)" : "What needs another look"}
              value={reason} onChange={(e) => setReason(e.target.value)} className="min-w-64 flex-1" />
            <Button variant="primary" disabled={!reason.trim() || busy} onClick={() => changeStatus(pending)}>{pending.label}</Button>
            <Button variant="ghost" onClick={() => setPending(null)}>Cancel</Button>
          </div>
        )}
        {(rec || error || notice || r.draft.dropped.length > 0) && (
          <div className="space-y-2 border-t border-line px-4 py-3 text-sm">
            {rec && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-md bg-accent-soft px-3 py-2 text-ink">
                <span><span className="font-semibold">Recurring problem.</span> {rec}</span>
                {r.kind === "3d" && r.recurrence?.suggest_kind === "8d" && onStartEightD && (
                  <Button size="sm" variant="primary" onClick={onStartEightD}>Start an 8D</Button>
                )}
              </div>
            )}
            {error && <p className="rounded-md bg-danger-soft px-3 py-2 text-danger" role="alert">{error}</p>}
            {notice && <p className="rounded-md bg-success-soft px-3 py-2 text-success" role="status">{notice}</p>}
            {r.draft.dropped.length > 0 && (
              <details className="text-xs text-ink-muted">
                <summary className="cursor-pointer select-none">The rules removed {r.draft.dropped.length} AI line{r.draft.dropped.length === 1 ? "" : "s"} (no evidence in the log, or not allowed)</summary>
                <ul className="mt-1 list-disc pl-5">
                  {r.draft.dropped.map((d, i) => <li key={i}>{d.discipline}{d.field && ` ${d.field}`}: {d.reason}</li>)}
                </ul>
              </details>
            )}
          </div>
        )}
      </Card>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_320px]">
        <div className="min-w-0 space-y-4">
          <div role="tablist" aria-label="Report sections" className="flex gap-1 rounded-lg border border-line bg-surface p-1">
            {([["disciplines", "Disciplines"], ["rca", "Root cause tools"], ["history", "History"]] as const).map(([k, label]) => (
              <button key={k} role="tab" type="button" aria-selected={tab === k} onClick={() => setTab(k)}
                className={cx("h-10 flex-1 rounded-md text-sm font-medium transition-colors md:h-8",
                  tab === k ? "bg-surface-sunken text-ink shadow-card" : "text-ink-muted hover:text-ink")}>{label}</button>
            ))}
          </div>
          {tab === "disciplines" && r.layout.map((spec) => (
            <DisciplineCard key={spec.key} report={r} spec={spec} value={content.disciplines[spec.key]} issues={r.check.issues}
              editable={editable} onChange={(d) => { setContent({ ...content, disciplines: { ...content.disciplines, [spec.key]: d } }); setEdited(true); }} />
          ))}
          {tab === "rca" && (
            <RootCauseTools report={r} rca={content.rca} issues={r.check.issues} editable={editable}
              onChange={(rca) => { setContent({ ...content, rca }); setEdited(true); }} />
          )}
          {tab === "history" && <History r={r} />}
        </div>
        <aside className="space-y-4 lg:sticky lg:top-4 lg:self-start">
          <CheckPanel check={r.check} stale={!API_CONFIGURED && edited ? OFFLINE_CHECK : dirty ? "Unsaved changes: save to rerun the check." : null} />
          <Card>
            <CardHeader title="Disciplines" />
            <ul className="px-2 py-2">
              {r.layout.map((spec) => {
                const ok = disciplineDone(spec, r.check.issues);
                return (
                  <li key={spec.key}>
                    <a href={`#d-${spec.key}`} onClick={() => setTab("disciplines")}
                      className="flex items-center gap-2 rounded-md px-2 py-1.5 text-sm text-ink hover:bg-surface-sunken">
                      <span aria-hidden className={cx("size-2 rounded-full", ok ? "bg-success" : "bg-danger")} />
                      <span className="font-mono text-xs text-ink-muted">{spec.key}</span>
                      <span className="truncate">{spec.title}</span>
                      <span className="sr-only">{ok ? "complete" : "needs input"}</span>
                    </a>
                  </li>
                );
              })}
            </ul>
          </Card>
        </aside>
      </div>
    </div>
  );
}
