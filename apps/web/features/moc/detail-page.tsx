"use client";
/** Line › Changes › one request (brief 125): the reason, the risk check with each PFMEA row's RPN, the rollback
 *  plan, the approver slots (fixed rule rules.moc_routing, cited to ISO 9001 8.5.6 and IATF 16949 8.5.6.1), the
 *  decisions, the evidence that the change happened (a detected PLC change), and the requester's verification. */
import Link from "next/link";
import { useParams } from "next/navigation";
import { Suspense, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Field, Input } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { decideMoc, getMoc, kpiCheck, linkChange, markImplemented, submitMoc, unapproved, verifyMoc } from "./api";
import { approvalLine, canMarkImplemented, canVerify, rpnLabel, shortDate, slotWho } from "./logic";
import { KindBadge, MocFrame, StatusBadge } from "./shared";
import type { Moc, MocKpiCheck } from "./types";

const enc = encodeURIComponent;

function useAct(onDone: (m: Moc) => void) {
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const run = async (fn: () => Promise<Moc>) => {
    setBusy(true); setErr(null);
    try { onDone(await fn()); } catch (e) { setErr(e); } finally { setBusy(false); }
  };
  return { err, busy, run };
}

function Routing({ m, onDone }: { m: Moc; onDone: (m: Moc) => void }) {
  const [comment, setComment] = useState("");
  const { err, busy, run } = useAct(onDone);
  const r = m.routing;
  if (!r) return null;
  return (
    <Card aria-label="Approval" className="space-y-3 px-4 py-3">
      <h2 className="text-sm font-semibold text-ink">Approval</h2>
      <p role="status" className="text-sm text-ink">{approvalLine(r)}</p>
      <ul className="divide-y divide-line rounded-md border border-line">
        {r.slots.map((s) => (
          <li key={s.key} className="flex flex-col gap-0.5 px-3 py-2 sm:flex-row sm:items-center sm:justify-between">
            <span className="text-sm font-medium text-ink">{s.label}</span>
            <span className="flex items-center gap-2 text-sm text-ink-muted">
              {slotWho(s)}{s.satisfied_by_name ? <Badge tone="success">Approved</Badge> : <Badge tone={s.candidates.length ? "neutral" : "danger"}>Waiting</Badge>}
            </span>
          </li>
        ))}
      </ul>
      {r.reasons.map((x) => <p key={x} className="text-xs text-ink-muted">{x}</p>)}
      {r.warnings.map((x) => <p key={x} className="rounded-md bg-accent-soft px-3 py-2 text-sm text-accent-strong">{x}</p>)}
      <p className="text-xs text-ink-faint">Rules {r.rules.join(", ")}. {r.source}</p>
      {m.status === "review" && (
        <>
          {r.can_decide ? <p className="text-sm text-ink-muted">You are an approver for this change.</p> :
            <p className="text-sm text-ink-muted">{m.mine ? "You asked for this change, so someone else approves it. You can comment." : "You can comment. The approvers named above decide."}</p>}
          <Field label="Comment"><Input aria-label="Comment" value={comment} onChange={(e) => setComment(e.target.value)} placeholder="A note, or why you reject" /></Field>
          {err != null && <ErrorNotice error={err} />}
          <div className="flex flex-wrap gap-2">
            {r.can_decide && <Button variant="primary" disabled={busy} onClick={() => run(async () => { const x = await decideMoc(m.id, "approve", comment.trim() || null); setComment(""); return x; })}>Approve</Button>}
            {r.can_decide && <Button variant="danger" disabled={busy || !comment.trim()} onClick={() => run(() => decideMoc(m.id, "reject", comment.trim()))}>Reject</Button>}
            <Button variant="ghost" disabled={busy || !comment.trim()} onClick={() => run(async () => { const x = await decideMoc(m.id, "comment", comment.trim()); setComment(""); return x; })}>Comment</Button>
          </div>
        </>
      )}
    </Card>
  );
}

function Evidence({ m, lineId, onDone }: { m: Moc; lineId: string; onDone: (m: Moc) => void }) {
  const open = m.status === "approved" || m.status === "implemented";
  const changes = useLoad(() => (m.kind === "plc" && open ? unapproved(lineId) : Promise.resolve(null)), [m.id, m.status, m.links.length]);
  const { err, busy, run } = useAct(onDone);
  const mine = (changes.data?.items ?? []).filter((c) => m.machine_ids.includes(c.machine_id));
  if (m.status === "draft" || m.status === "review" || m.status === "rejected") return null;
  return (
    <Card aria-label="Evidence" className="space-y-3 px-4 py-3">
      <h2 className="text-sm font-semibold text-ink">Evidence the change was made</h2>
      {m.links.length === 0 ? <p className="text-sm text-ink-muted">Nothing linked yet.</p> : (
        <ul className="divide-y divide-line">
          {m.links.map((l) => (
            <li key={l.id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
              <span className="text-ink">{l.plc_change_id ? "Detected PLC change" : l.parameter_id ? "Parameter" : l.project_id ? "Project" : "Line main revision"}
                {l.note ? ` · ${l.note}` : ""}</span>
              <span className="flex items-center gap-2">
                {l.retroactive && <Badge tone="danger">Dated before the approval</Badge>}
                {l.href && <Link className="text-accent-strong underline" href={l.href}>Open</Link>}
              </span>
            </li>
          ))}
        </ul>
      )}
      {m.kind === "plc" && open && (
        <div>
          <p className="mb-1 text-sm font-medium text-ink">Detected PLC changes on these machines with no approved request</p>
          {mine.length === 0 ? <p className="text-sm text-ink-muted">None right now. When the collector uploads the changed program, it appears here to link.</p> : (
            <ul className="divide-y divide-line rounded-md border border-line">
              {mine.map((c) => (
                <li key={c.change_id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-sm">
                  <span className="text-ink">{c.machine_name} · detected {shortDate(c.detected_at)}</span>
                  <Button size="sm" disabled={busy} onClick={() => run(() => linkChange(m.id, c.change_id))}>Link to {m.ref}</Button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {err != null && <ErrorNotice error={err} />}
      {canMarkImplemented(m) && (
        <Button disabled={busy} onClick={() => run(() => markImplemented(m.id))}>Mark as implemented</Button>
      )}
    </Card>
  );
}

function Verify({ m, onDone }: { m: Moc; onDone: (m: Moc) => void }) {
  const [note, setNote] = useState("");
  const [withKpi, setWithKpi] = useState(true);
  const [preview, setPreview] = useState<MocKpiCheck | null>(null);
  const { err, busy, run } = useAct(onDone);
  if (m.status === "verified") {
    return (
      <Card aria-label="Verification" className="space-y-1 px-4 py-3">
        <h2 className="text-sm font-semibold text-ink">Verified</h2>
        <p className="text-sm text-ink">{m.verify_note} <span className="text-ink-muted">· {shortDate(m.verified_at)}</span></p>
        {m.kpi_check && <KpiLine k={m.kpi_check} />}
      </Card>
    );
  }
  if (!canVerify(m)) return null;
  return (
    <Card aria-label="Verification" className="space-y-3 px-4 py-3">
      <h2 className="text-sm font-semibold text-ink">Verify the result</h2>
      <p className="text-sm text-ink-muted">Only you, as the requester, confirm that the change did what it should and nothing else broke.</p>
      <Field label="What you saw"><Input aria-label="What you saw" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Three shifts, no jams, torque in range" /></Field>
      <label className="flex min-h-[44px] items-center gap-2 text-sm text-ink">
        <input type="checkbox" className="size-4" checked={withKpi} onChange={(e) => setWithKpi(e.target.checked)} />
        Keep the OEE before/after check with the verification
      </label>
      <Button size="sm" variant="ghost" onClick={async () => setPreview(await kpiCheck(m.id))}>Preview the KPI check</Button>
      {preview && <KpiLine k={preview} />}
      {err != null && <ErrorNotice error={err} />}
      <Button variant="primary" disabled={busy || !note.trim()} onClick={() => run(() => verifyMoc(m.id, note.trim(), withKpi))}>Confirm result</Button>
    </Card>
  );
}

function KpiLine({ k }: { k: MocKpiCheck }) {
  const label = { improved: "OEE improved", worse: "OEE got worse", no_change: "OEE did not change", not_enough_data: "Not enough data for a KPI check" }[k.label];
  return (
    <p className="text-sm text-ink">
      <Badge tone={k.label === "improved" ? "success" : k.label === "worse" ? "danger" : "neutral"}>{label}</Badge>
      {k.oee_points != null && <span className="ml-2">{k.oee_points >= 0 ? "+" : ""}{k.oee_points.toFixed(1)} OEE points</span>}
      <span className="block text-xs text-ink-muted">{k.note}</span>
    </p>
  );
}

function Detail({ lineId, mocId, tick }: { lineId: string; mocId: string; tick: number }) {
  const res = useLoad(() => getMoc(mocId), [mocId, tick]);
  const [cur, setCur] = useState<Moc | null>(null);
  const [err, setErr] = useState<unknown>(null);
  if (res.error != null) return <ErrorNotice error={res.error} />;
  if (!res.data) return <SkeletonRows rows={6} label="Loading change request" />;
  const m = cur ?? res.data;
  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_380px]">
      <div className="space-y-4">
        <Card aria-label="The change" className="space-y-3 px-4 py-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-xs text-ink-muted">{m.ref}</span><KindBadge kind={m.kind} /><StatusBadge status={m.status} />
            {m.safety && <Badge tone="danger">Touches safety</Badge>}
          </div>
          <h2 className="text-lg font-semibold text-ink">{m.title}</h2>
          <dl className="grid gap-3 text-sm sm:grid-cols-2">
            <div><dt className="text-xs text-ink-muted">Why</dt><dd className="whitespace-pre-wrap text-ink">{m.reason}</dd></div>
            <div><dt className="text-xs text-ink-muted">Machines</dt><dd className="text-ink">{m.machine_names.join(", ")}</dd></div>
            <div><dt className="text-xs text-ink-muted">Requested by</dt><dd className="text-ink">{m.requester_name} · {shortDate(m.submitted_at ?? m.created_at)}</dd></div>
            <div><dt className="text-xs text-ink-muted">Rollback plan</dt><dd className="whitespace-pre-wrap text-ink">{m.rollback_plan ?? "Not written yet"}</dd></div>
          </dl>
          <p className="rounded-md bg-surface-sunken px-3 py-2 text-sm text-ink">{m.next_step}</p>
          {m.status === "draft" && m.mine && (
            <Button variant="primary" onClick={async () => { try { setCur(await submitMoc(m.id)); } catch (e) { setErr(e); } }}>Send for approval</Button>
          )}
          {err != null && <ErrorNotice error={err} />}
          {m.status === "rejected" && <p className="text-sm text-danger">Rejected: {m.rejected_reason}</p>}
        </Card>
        <Card aria-label="Risk check" className="space-y-2 px-4 py-3">
          <h2 className="text-sm font-semibold text-ink">Risk check</h2>
          {m.risk_notes && <p className="whitespace-pre-wrap text-sm text-ink">{m.risk_notes}</p>}
          {m.fmea_rows.length === 0 ? <p className="text-sm text-ink-muted">No PFMEA rows linked.</p> : (
            <ul className="divide-y divide-line rounded-md border border-line">
              {m.fmea_rows.map((r) => (
                <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-sm">
                  <span className="text-ink">{r.item}: {r.failure_mode}<span className="block text-xs text-ink-muted">{r.fmea_title}</span></span>
                  <Badge tone={r.ap === "H" ? "danger" : "neutral"}>{rpnLabel(r.rpn, r.ap)}</Badge>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Evidence m={m} lineId={lineId} onDone={setCur} />
        <Verify m={m} onDone={setCur} />
      </div>
      <div className="space-y-4">
        <Routing m={m} onDone={setCur} />
        <Card aria-label="History">
          <CardHeader title="Decisions" subtitle="Kept as the audit trail; nothing is edited or deleted" />
          {m.approvals.length === 0 ? <p className="px-4 pb-3 text-sm text-ink-muted">No decisions yet.</p> : (
            <ol className="divide-y divide-line">
              {m.approvals.map((a) => (
                <li key={a.id} className="px-4 py-2.5 text-sm">
                  <span className="font-medium text-ink">{a.approver_name}</span>{" "}
                  <span className="text-ink-muted">{a.decision === "approve" ? "approved" : a.decision === "reject" ? "rejected" : "commented"} · {shortDate(a.created_at)}
                    {a.covering_for ? ` (covering for ${a.covering_for})` : ""}</span>
                  {a.comment && <p className="text-ink">{a.comment}</p>}
                </li>
              ))}
            </ol>
          )}
        </Card>
      </div>
    </div>
  );
}

function Inner() {
  const { id, mocId } = useParams<{ id: string; mocId: string }>();
  const [tick, setTick] = useState(0);
  return (
    <MocFrame title="Change request" crumbs={[{ label: "Request" }]} onViewer={() => setTick((t) => t + 1)}
      description="Reason, risk check, approvals, evidence and verification for one change." actions={
        <Link href={`/lines/${enc(id)}/changes`} className="text-sm text-accent-strong underline">All changes</Link>}>
      {(lineId) => <Detail lineId={lineId} mocId={mocId} tick={tick} />}
    </MocFrame>
  );
}

export default function MocDetailPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Inner /></Suspense>;
}
