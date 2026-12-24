"use client";
/** PM recommendations: each with its rule, evidence and assumptions. A person accepts or rejects; nothing is
 *  applied. Accepted changes leave as a CSV for the CMMS (read-only toward the CMMS). */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { optimistic } from "@/lib/api/optimistic";
import { Badge, Button, Card, EmptyState, Input, Select } from "@/components/ui/primitives";
import { analyseLine, decide, exportCmmsCsv } from "./api";
import { ACTION_LABEL, ACTION_TONE, PATTERN_LABEL, intervalChange, sortRecommendations } from "./logic";
import type { PmRecommendation } from "./types";
import { Needs } from "@/features/write-access/needs";

function RecCard({ r, onChange }: { r: PmRecommendation; onChange: (r: PmRecommendation) => void }) {
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const [failure, setFailure] = useState("");
  /** Shows the decision at once; a refusal puts the card back as it was and says why (brief 260). */
  const run = async (accept: boolean) => {
    const why = accept ? undefined : reason.trim();
    setFailure(""); setRejecting(false);
    const res = await optimistic({
      apply: () => onChange({ ...r, status: accept ? "accepted" : "rejected", decision_reason: why ?? null, decided_at: new Date().toISOString() }),
      rollback: () => onChange(r),
      commit: () => decide(r.id, accept, why),
      reconcile: onChange,
    });
    if (!res.ok) setFailure(res.error);
  };
  const thin = r.data_status === "not_enough_data";
  return (
    <li id={r.id} className="rounded-lg border border-line bg-surface px-4 py-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={ACTION_TONE[r.action]}>{ACTION_LABEL[r.action]}</Badge>
            {thin && <Badge tone="neutral">Not enough data</Badge>}
            {r.status !== "proposed" && <Badge tone={r.status === "accepted" ? "success" : "neutral"}>{r.status === "accepted" ? (r.exported_at ? "Accepted · exported" : "Accepted") : "Rejected"}</Badge>}
          </div>
          <h3 className="mt-1 text-sm font-semibold text-ink">{r.title}</h3>
          <p className="text-xs text-ink-muted">
            {r.machine_name}{r.cmms_task_id && <> · CMMS <span className="font-mono">{r.cmms_task_id}</span></>}
            {r.fault_code && <> · fault <span className="font-mono">{r.fault_code}</span></>}
          </p>
        </div>
        <div className="text-right text-sm tabular-nums text-ink">{intervalChange(r)}</div>
      </div>
      <ul className="mt-2 space-y-0.5 text-sm text-ink">
        {r.reasons.map((x, i) => <li key={i}>{x}</li>)}
      </ul>
      <p className="mt-2 text-xs text-ink-muted">
        Rule verdict · <span className="font-mono">{r.rule_id}</span> {r.rule}
        {r.fit?.status === "ok" && <> · {PATTERN_LABEL[r.fit.pattern]} (β {r.fit.beta?.toFixed(2)}, n={r.fit.n})</>}
      </p>
      <details className="mt-2 text-sm">
        <summary className="cursor-pointer text-xs font-medium text-ink-muted hover:text-ink">Evidence and assumptions</summary>
        <div className="mt-2 grid gap-3 md:grid-cols-2">
          <ul className="space-y-0.5 text-xs text-ink">
            {r.evidence.map((e, i) => <li key={i}><span className="text-ink-faint">{e.kind.replace("_", " ")}:</span> {e.label}</li>)}
          </ul>
          <div>
            <ul className="list-disc space-y-0.5 pl-4 text-xs text-ink-muted">{r.assumptions.map((a, i) => <li key={i}>{a}</li>)}</ul>
            <p className="mt-2 text-xs text-ink-faint">{r.source}</p>
          </div>
        </div>
      </details>
      {r.status === "proposed" && (
        <div className="mt-3 flex flex-wrap items-end gap-2">
          {!rejecting ? (
            <>
              <Button variant="primary" size="sm" onClick={() => run(true)}>Accept</Button>
              <Button size="sm" onClick={() => setRejecting(true)}>Reject</Button>
            </>
          ) : (
            <>
              <label className="sr-only" htmlFor={`why-${r.id}`}>Why reject</label>
              <Input id={`why-${r.id}`} className="h-10 min-w-0 flex-1 md:h-9" placeholder="Why reject (required)"
                value={reason} onChange={(e) => setReason(e.target.value)} maxLength={1000} />
              <Button size="sm" variant="danger" disabled={!reason.trim()} onClick={() => run(false)}>Reject</Button>
              <Button size="sm" variant="ghost" onClick={() => setRejecting(false)}>Cancel</Button>
            </>
          )}
        </div>
      )}
      {failure && <p role="alert" className="mt-2 text-sm text-danger">{failure} It is back as it was.</p>}
    </li>
  );
}

export function RecommendationsPanel({ lineId, items, note, onChange, onAnalysed }: {
  lineId: string; items: PmRecommendation[]; note: string;
  onChange: (r: PmRecommendation) => void; onAnalysed: () => void;
}) {
  const [days, setDays] = useState(365);
  const [busy, setBusy] = useState<"analyse" | "export" | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const sorted = sortRecommendations(items);
  const acceptedOpen = items.filter((r) => r.status === "accepted" && !r.exported_at).length;
  const analyse = async () => {
    setBusy("analyse"); setError(null); setMsg(null);
    try { const r = await analyseLine(lineId, days); setMsg(`${r.recommendations.length} recommendations for ${r.machines} machines.`); onAnalysed(); }
    catch (e) { setError(e); } finally { setBusy(null); }
  };
  const exportCsv = async () => {
    setBusy("export"); setError(null); setMsg(null);
    try { setMsg(`Saved ${await exportCmmsCsv(lineId)}. Import it into your CMMS.`); onAnalysed(); }
    catch (e) { setError(e); } finally { setBusy(null); }
  };
  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-4 py-3">
        <div className="min-w-0">
          <h2 className="text-sm font-semibold text-ink">Recommendations</h2>
          <p className="text-xs text-ink-muted">{note}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label className="sr-only" htmlFor="pm-window">Failure history</label>
          <Select id="pm-window" className="h-10 !w-40 md:h-9" value={days} onChange={(e) => setDays(Number(e.target.value))}>
            <option value={180}>Last 6 months</option>
            <option value={365}>Last 12 months</option>
            <option value={730}>Last 24 months</option>
          </Select>
          <Needs action="plant_settings.maintenance"><Button size="sm" disabled={busy != null} onClick={analyse}>{busy === "analyse" ? "Analysing…" : "Analyse failures"}</Button></Needs>
          <Button size="sm" variant="primary" disabled={busy != null || acceptedOpen === 0} onClick={exportCsv}>
            Export CSV for CMMS{acceptedOpen > 0 ? ` (${acceptedOpen})` : ""}
          </Button>
        </div>
      </div>
      <div className="px-4 py-3">
        {msg && <p className="mb-3 text-sm text-ink-muted" role="status">{msg}</p>}
        {error != null && <ErrorNotice className="mb-3" error={error} />}
        {sorted.length === 0 ? (
          <EmptyState title="No recommendations yet"
            body="Import PM tasks, then analyse the line's failure history. Each recommendation shows its evidence and the rule used." />
        ) : <ul className="space-y-3">{sorted.map((r) => <RecCard key={r.id} r={r} onChange={onChange} />)}</ul>}
      </div>
    </Card>
  );
}
