"use client";
import Link from "next/link";
import { useState } from "react";
import { Badge, Button, Card, Input } from "@/components/ui/primitives";
import { createWorkOrder, getProposal, setStatus } from "./api";
import { InputsEditor } from "./inputs-editor";
import { PartAvailability } from "@/features/parts/part-availability";
import { CATEGORY_LABEL, HORIZON_LABEL, STATUS_LABEL, formatRange, partCatalogs, paybackText, statusActions, type StatusAction } from "./logic";
import { PaybackTable } from "./payback-table";
import type { Proposal, ProposalSource, StatusChange } from "./types";

const STATUS_TONE = { draft: "neutral", accepted: "success", rejected: "danger", done: "info" } as const;
const KIND_LABEL: Record<ProposalSource["kind"], string> = {
  loss: "Loss data", work_order: "Work order", part: "Part", drift: "Process drift", manual: "Manual", machine: "Machine",
};

function SourceList({ sources }: { sources: ProposalSource[] }) {
  return (
    <ul className="space-y-1.5">
      {sources.map((s) => (
        <li key={s.id} className="text-sm">
          <span className="mr-2 inline-block min-w-24 text-xs font-medium text-ink-muted">{KIND_LABEL[s.kind]}</span>
          {s.href ? <Link href={s.href} className="text-ink underline-offset-2 hover:underline">{s.label}</Link> : <span className="text-ink">{s.label}</span>}
          {s.detail && <span className="block pl-0 text-xs text-ink-faint sm:pl-26">{s.detail}</span>}
        </li>
      ))}
    </ul>
  );
}

function History({ items }: { items: StatusChange[] }) {
  return (
    <ol className="space-y-1 text-xs text-ink-muted">
      {items.map((h, i) => (
        <li key={i}>
          <span className="tabular-nums">{new Date(h.changed_at).toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" })} UTC</span>
          {" · "}{h.from_status ? `${STATUS_LABEL[h.from_status]} → ${STATUS_LABEL[h.to_status]}` : `Created as ${STATUS_LABEL[h.to_status].toLowerCase()}`}
          {h.reason && <span className="text-ink"> · “{h.reason}”</span>}
        </li>
      ))}
    </ol>
  );
}

/** One option for one loss: what to do and why (AI, cited), the money (rules.payback, editable inputs),
 *  and the decision (a person). */
export function ProposalCard({ proposal, onChange, plantId }: { proposal: Proposal; onChange: (p: Proposal) => void; plantId?: string | null }) {
  const p = proposal;
  const [open, setOpen] = useState<"none" | "payback" | "edit">("none");
  const [history, setHistory] = useState<StatusChange[] | null>(p.history ?? null);
  const [rejecting, setRejecting] = useState<StatusAction | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function act(fn: () => Promise<Proposal>) {
    setBusy(true); setError(null);
    try {
      const next = await fn();
      onChange(next);
      if (next.history) setHistory(next.history);
      setRejecting(null); setReason("");
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  async function toggleHistory() {
    if (history) { setHistory(null); return; }
    try { setHistory((await getProposal(p.id)).history ?? []); } catch (e) { setError((e as Error).message); }
  }

  const pb = p.payback;
  return (
    <Card id={p.id} className="scroll-mt-24">
      <div className="space-y-3 px-4 py-3">
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge tone={p.horizon === "short" ? "info" : "accent"}>{HORIZON_LABEL[p.horizon]}</Badge>
          <Badge>{CATEGORY_LABEL[p.category]}</Badge>
          <Badge tone={STATUS_TONE[p.status]}>{STATUS_LABEL[p.status]}</Badge>
          <span className="text-xs text-ink-faint">{p.label}</span>
        </div>
        <h3 className="text-base font-semibold text-ink">{p.title}</h3>
        <div className="grid gap-3 text-sm lg:grid-cols-2">
          <div>
            <div className="text-xs font-medium text-ink-muted">What to do</div>
            <p className="text-ink">{p.what}</p>
            <Link className="mt-1 inline-block text-xs font-medium text-ink underline underline-offset-2" href={`/cad/new?proposal=${encodeURIComponent(p.id)}&proposal_title=${encodeURIComponent(p.title)}&request=${encodeURIComponent(p.what)}`}>Make a part for this</Link>
          </div>
          <div>
            <div className="text-xs font-medium text-ink-muted">Why</div>
            <p className="text-ink">{p.why}</p>
          </div>
        </div>
        {p.risks.length > 0 && (
          <div className="text-sm">
            <div className="text-xs font-medium text-ink-muted">Risks and checks</div>
            <ul className="list-disc pl-5 text-ink">{p.risks.map((r) => <li key={r}>{r}</li>)}</ul>
          </div>
        )}

        <div className="grid grid-cols-1 gap-2 rounded-md bg-surface-sunken px-3 py-2 sm:grid-cols-3">
          <div><div className="text-xs text-ink-muted">One-time cost (est.)</div><div className="text-sm font-semibold tabular-nums text-ink">{formatRange(pb.one_time_cost)}</div></div>
          <div><div className="text-xs text-ink-muted">Simple payback (est.)</div><div className="text-sm font-semibold tabular-nums text-ink">{paybackText(pb.payback_months)}</div></div>
          <div><div className="text-xs text-ink-muted">Net over 3 years (est.)</div><div className={`text-sm font-semibold tabular-nums ${pb.net_3yr && (pb.net_3yr.low ?? 0) < 0 ? "text-danger" : "text-ink"}`}>{formatRange(pb.net_3yr)}</div></div>
        </div>

        {partCatalogs(p).length > 0 && (
          <div className="space-y-1.5">
            <div className="text-xs font-medium text-ink-muted">Parts</div>
            {partCatalogs(p).map((c) => (
              <div key={c}>
                <div className="mb-1"><span className="font-mono text-[13px] text-ink">{c}</span></div>
                <PartAvailability catalogNumber={c} plantId={plantId} from="proposal" />
              </div>
            ))}
          </div>
        )}

        <details className="group">
          <summary className="cursor-pointer text-sm font-medium text-ink-muted hover:text-ink">Evidence ({p.sources.length})</summary>
          <div className="mt-2"><SourceList sources={p.sources} /></div>
        </details>

        {open === "payback" && <PaybackTable payback={pb} />}
        {open === "edit" && <InputsEditor proposal={p} onCancel={() => setOpen("payback")} onSaved={(n) => { onChange(n); setOpen("payback"); }} />}
        {history && <History items={history} />}

        {p.work_order_external_id && (
          <p className="text-sm text-ink">Work order <span className="font-mono text-[13px]">{p.work_order_external_id}</span> opened in this app (nothing is sent to your CMMS).</p>
        )}
        {error && <p role="alert" className="rounded-md bg-danger-soft px-3 py-2 text-sm text-danger">{error}</p>}

        {rejecting ? (
          <form className="flex flex-col gap-2 sm:flex-row" onSubmit={(e) => { e.preventDefault(); if (reason.trim()) void act(() => setStatus(p.id, rejecting.to, reason.trim())); }}>
            <label className="sr-only" htmlFor={`reason-${p.id}`}>Why reject</label>
            <Input id={`reason-${p.id}`} className="h-10 flex-1" placeholder="Why reject (kept in the history)" value={reason} onChange={(e) => setReason(e.target.value)} autoFocus />
            <div className="flex gap-2">
              <Button type="submit" variant="danger" disabled={busy || !reason.trim()}>Reject</Button>
              <Button type="button" variant="ghost" onClick={() => setRejecting(null)}>Cancel</Button>
            </div>
          </form>
        ) : (
          <div className="flex flex-wrap items-center gap-2 border-t border-line pt-3">
            {statusActions(p.status).map((a) => (
              <Button key={a.to} size="sm" variant={a.variant} disabled={busy}
                onClick={() => (a.needsReason ? setRejecting(a) : void act(() => setStatus(p.id, a.to)))}>{a.label}</Button>
            ))}
            {p.status === "accepted" && !p.work_order_id && (
              <Button size="sm" variant="secondary" disabled={busy} onClick={() => void act(() => createWorkOrder(p.id))}>Create work order</Button>
            )}
            <span className="ml-auto flex flex-wrap gap-1">
              <Button size="sm" variant="ghost" aria-expanded={open === "payback"} onClick={() => setOpen(open === "payback" ? "none" : "payback")}>
                {open === "payback" ? "Hide payback" : "Payback details"}
              </Button>
              {(p.status === "draft" || p.status === "accepted") && (
                <Button size="sm" variant="ghost" aria-expanded={open === "edit"} onClick={() => setOpen(open === "edit" ? "none" : "edit")}>Edit inputs</Button>
              )}
              <Button size="sm" variant="ghost" aria-expanded={!!history} onClick={() => void toggleHistory()}>{history ? "Hide history" : "History"}</Button>
            </span>
          </div>
        )}
      </div>
    </Card>
  );
}
