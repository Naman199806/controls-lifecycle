"use client";
/** Line › Changes (brief 125): every change to the line is requested, risk-checked, approved and recorded. The
 *  register of requests with their status, PLC changes detected with no approved request (flagged, never blocked),
 *  and the audit export (CSV and PDF) for IATF 16949 / ISO 9001 reviews. */
import Link from "next/link";
import { useParams } from "next/navigation";
import { Suspense, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, ButtonLink, Card, CardHeader, EmptyState, Select, Stat } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { downloadRegister, listMoc, unapproved } from "./api";
import { READ_ONLY_NOTE, STATUSES, STATUS_LABEL, approvalLine, shortDate, unapprovedSummary } from "./logic";
import { KindBadge, MocFrame, StatusBadge } from "./shared";
import type { MocStatus } from "./types";

const enc = encodeURIComponent;

function Unapproved({ lineId, tick }: { lineId: string; tick: number }) {
  const res = useLoad(() => unapproved(lineId), [lineId, tick]);
  if (res.error != null) return <ErrorNotice error={res.error} />;
  if (!res.data) return <SkeletonRows rows={2} label="Checking PLC changes" />;
  const u = res.data;
  return (
    <Card aria-label="Unapproved PLC changes">
      <CardHeader title="PLC changes without an approved request" subtitle={unapprovedSummary(u)}
        actions={<Badge tone={u.count ? "danger" : "success"}>{u.count ? `${u.count} flagged` : "All covered"}</Badge>} />
      <p className="px-4 pb-2 text-xs text-ink-muted">{u.note || READ_ONLY_NOTE}</p>
      {u.items.length > 0 && (
        <ul className="divide-y divide-line">
          {u.items.map((c) => (
            <li key={c.change_id} className="flex flex-col gap-1 px-4 py-2.5 sm:flex-row sm:items-center sm:justify-between">
              <span>
                <span className="flex items-center gap-2 text-sm font-medium text-ink">
                  <Badge tone="danger">{c.label}</Badge>{c.machine_name}
                </span>
                <span className="block text-xs text-ink-muted">
                  Detected {shortDate(c.detected_at)}
                  {c.candidates.length ? ` · approved request to link: ${c.candidates.map((m) => m.ref).join(", ")}` :
                    c.pending.length ? ` · request in review: ${c.pending.map((m) => m.ref).join(", ")}` : " · no request on file"}
                </span>
              </span>
              <span className="flex flex-wrap gap-2">
                <Link className="text-sm text-accent-strong underline focus-visible:outline-2 focus-visible:outline-accent" href={c.href}>See the change</Link>
                {c.candidates.map((m) => (
                  <Link key={m.id} className="text-sm text-accent-strong underline focus-visible:outline-2 focus-visible:outline-accent"
                    href={`/lines/${enc(lineId)}/changes/${enc(m.id)}`}>Link to {m.ref}</Link>
                ))}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function Register({ lineId, tick }: { lineId: string; tick: number }) {
  const [status, setStatus] = useState<MocStatus | "">("");
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const res = useLoad(() => listMoc(lineId, status || undefined), [lineId, status, tick]);
  const exp = async (f: "csv" | "pdf") => {
    setBusy(true); setErr(null);
    try { await downloadRegister(lineId, f, status || undefined); } catch (e) { setErr(e); } finally { setBusy(false); }
  };
  return (
    <Card aria-label="Change requests">
      <CardHeader title="Change register" subtitle="Who asked, who approved, when it was made and whether it worked"
        actions={<span className="flex gap-2">
          <Button size="sm" disabled={busy} onClick={() => exp("csv")}>Export CSV</Button>
          <Button size="sm" disabled={busy} onClick={() => exp("pdf")}>Export PDF</Button>
        </span>} />
      <div className="px-4 pb-3">
        <Select aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value as MocStatus | "")} className="sm:w-56">
          <option value="">All statuses</option>
          {STATUSES.map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}
        </Select>
      </div>
      {err != null && <ErrorNotice error={err} className="mx-4 mb-3" />}
      {res.error != null ? <ErrorNotice error={res.error} className="mx-4 mb-3" /> : !res.data ? <SkeletonRows rows={4} label="Loading change requests" /> :
        res.data.length === 0 ? (
          <EmptyState title={status ? "No requests with this status" : "No change requests yet"}
            body="Ask for approval before changing a PLC program, a parameter, a fixture or a part. The request keeps the reason, the risk check and the rollback plan."
            action={<ButtonLink href={`/lines/${enc(lineId)}/changes/new`} variant="primary">Request a change</ButtonLink>} />
        ) : (
          <ul className="divide-y divide-line" aria-label="Change requests">
            {res.data.map((m) => (
              <li key={m.id}>
                <Link href={`/lines/${enc(lineId)}/changes/${enc(m.id)}`}
                  className="flex min-h-[48px] flex-col gap-1 px-4 py-2.5 hover:bg-surface-sunken focus-visible:outline-2 focus-visible:outline-accent sm:flex-row sm:items-center sm:justify-between">
                  <span>
                    <span className="block text-sm font-medium text-ink"><span className="font-mono text-xs text-ink-muted">{m.ref}</span> {m.title}</span>
                    <span className="block text-xs text-ink-muted">
                      {m.machine_names.join(", ")} · {m.requester_name} · {shortDate(m.submitted_at ?? m.created_at)}
                      {m.status === "review" && m.routing ? ` · ${approvalLine(m.routing)}` : ""}
                    </span>
                  </span>
                  <span className="flex flex-wrap items-center gap-1.5">
                    {m.safety && <Badge tone="danger">Touches safety</Badge>}
                    {m.max_rpn != null && <Badge>RPN {m.max_rpn}</Badge>}
                    <KindBadge kind={m.kind} /><StatusBadge status={m.status} />
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
    </Card>
  );
}

function Body({ lineId, tick }: { lineId: string; tick: number }) {
  const all = useLoad(() => listMoc(lineId), [lineId, tick]);
  const count = (s: MocStatus) => (all.data ?? []).filter((m) => m.status === s).length;
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Stat label="In review" value={count("review")} hint="waiting for approvers" tone="accent" />
        <Stat label="Approved" value={count("approved") + count("implemented")} hint="to make or verify" />
        <Stat label="Verified" value={count("verified")} hint="result confirmed" />
        <Stat label="Rejected" value={count("rejected")} hint="not made" />
      </div>
      <Unapproved lineId={lineId} tick={tick} />
      <Register lineId={lineId} tick={tick} />
    </div>
  );
}

function Inner() {
  const [tick, setTick] = useState(0);
  const { id } = useParams<{ id: string }>();
  return (
    <MocFrame title="Management of change" onViewer={() => setTick((t) => t + 1)}
      description="Every change to the line is requested, risk-checked, approved and recorded: PLC edits, parameters, fixtures, parts and procedures."
      actions={<ButtonLink variant="primary" href={`/lines/${enc(id)}/changes/new`}>Request a change</ButtonLink>}>
      {(lineId) => <Body lineId={lineId} tick={tick} />}
    </MocFrame>
  );
}

export default function ChangesPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Inner /></Suspense>;
}
