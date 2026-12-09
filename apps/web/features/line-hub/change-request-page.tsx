"use client";
/** Line main › change request (brief 121): the "pull request". Each item with a readable diff against line main, the
 *  reason, who it is routed to today (fixed rule: the owner, or the backup covering while the owner is away; safety
 *  content always needs the owner or a safety reviewer), the reviews, and approve / request changes. Approving
 *  merges it into line main as a new released revision with the approver's name. */
import { useParams } from "next/navigation";
import { Suspense, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Field, Input } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { closeChangeRequest, getChangeRequest, review } from "./api";
import { KIND_LABEL, diffSummary, routingLine, whenLabel } from "./logic";
import { DiffView } from "@/components/ui/diff-view";
import { CrStatusBadge, LineHubFrame } from "./shared";
import type { ChangeRequest, Decision } from "./types";

const enc = encodeURIComponent;

function Decide({ cr, onDone }: { cr: ChangeRequest; onDone: (c: ChangeRequest) => void }) {
  const [comment, setComment] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const act = async (d: Decision) => {
    setBusy(true); setErr(null);
    try { onDone(await review(cr.id, d, comment.trim() || null)); setComment(""); } catch (e) { setErr(e); } finally { setBusy(false); }
  };
  const open = ["open", "changes_requested", "approved"].includes(cr.status);
  if (!open) return null;
  return (
    <Card aria-label="Review" className="space-y-3 px-4 py-3">
      <h2 className="text-sm font-semibold text-ink">Review</h2>
      {cr.can_approve ? (
        <p className="text-sm text-ink-muted">You may approve this change. Approving publishes it to line main with your name as approver.</p>
      ) : (
        <p className="text-sm text-ink-muted">{cr.mine ? "A steward reviews your change; you can comment or close it." : "You can comment. A steward the routing names approves."}</p>
      )}
      <Field label="Comment"><Input aria-label="Comment" value={comment} onChange={(e) => setComment(e.target.value)} placeholder="What to change, or a note" /></Field>
      {err != null && <ErrorNotice error={err} />}
      <div className="flex flex-wrap gap-2">
        {cr.can_approve && <Button variant="primary" disabled={busy} onClick={() => act("approve")}>Approve and publish</Button>}
        {cr.can_approve && <Button disabled={busy || !comment.trim()} onClick={() => act("request_changes")}>Request changes</Button>}
        <Button variant="ghost" disabled={busy || !comment.trim()} onClick={() => act("comment")}>Comment</Button>
        {cr.mine && <Button variant="danger" disabled={busy} onClick={async () => {
          setBusy(true);
          try { onDone(await closeChangeRequest(cr.id, comment.trim() || "Closed by the author")); } catch (e) { setErr(e); } finally { setBusy(false); }
        }}>Close</Button>}
      </div>
    </Card>
  );
}

function CrBody({ lineId, crId, tick }: { lineId: string; crId: string; tick: number }) {
  const res = useLoad(() => getChangeRequest(crId), [crId, tick]);
  const [cur, setCur] = useState<ChangeRequest | null>(null);
  if (res.error != null) return <ErrorNotice error={res.error} />;
  if (!res.data) return <SkeletonRows rows={6} label="Loading change request" />;
  const cr = cur ?? res.data;
  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_360px]">
      <div className="space-y-4">
        <Card className="px-4 py-3">
          <div className="flex flex-wrap items-center gap-2">
            <CrStatusBadge status={cr.status} />
            {cr.safety && <Badge tone="danger">Touches safety: {cr.safety_matched.join(", ")}</Badge>}
            <Badge>{cr.source === "floor_suggestion" ? "Suggested from the floor" : "From a workspace"}</Badge>
          </div>
          <h2 className="mt-2 text-lg font-semibold text-ink">{cr.title}</h2>
          <p className="text-sm text-ink-muted">{cr.author_name} · {whenLabel(cr.created_at)} · {diffSummary(cr.diff_summary)}</p>
          <p className="mt-2 text-sm text-ink"><span className="font-medium">Why:</span> {cr.reason}</p>
          {cr.status === "merged" && (
            <p role="status" className="mt-2 rounded-md bg-success-soft px-3 py-2 text-sm text-success">
              Merged into line main · {routingLine(cr)} <a className="underline" href={`/lines/${enc(lineId)}/hub`}>Open line main</a>
            </p>
          )}
        </Card>
        {cr.items.map((i) => (
          <Card key={i.id} aria-label={`Changes to ${i.title}`}>
            <CardHeader title={i.title} subtitle={`${KIND_LABEL[i.kind] ?? i.kind}${i.is_new ? " · new to line main" : " · edits the current revision"}`} />
            <div className="border-t border-line py-1"><DiffView diff={i.diff} label={`Diff for ${i.title}`} /></div>
          </Card>
        ))}
      </div>
      <div className="space-y-4">
        {cr.routing && (
          <Card aria-label="Routing" className="space-y-1.5 px-4 py-3">
            <h2 className="text-sm font-semibold text-ink">Who reviews</h2>
            <p className="text-sm text-ink">{routingLine(cr)}</p>
            {cr.routing.reasons.map((r) => <p key={r} className="text-xs text-ink-muted">{r}</p>)}
            {cr.routing.warnings.map((w) => <p key={w} className="text-xs text-accent-strong">{w}</p>)}
            <p className="text-xs text-ink-faint">Rule verdict {cr.routing.rule} · {cr.routing.source}</p>
          </Card>
        )}
        <Decide cr={cr} onDone={setCur} />
        <Card aria-label="Reviews">
          <CardHeader title="Reviews" />
          {cr.reviews.length === 0 ? <p className="px-4 pb-3 text-sm text-ink-muted">No reviews yet.</p> : (
            <ol className="divide-y divide-line">
              {cr.reviews.map((v) => (
                <li key={v.id} className="px-4 py-2.5 text-sm">
                  <span className="font-medium text-ink">{v.reviewer_name}</span>{" "}
                  <span className="text-ink-muted">{v.decision === "approve" ? "approved" : v.decision === "request_changes" ? "requested changes" : "commented"}
                    {v.covering_for ? ` (covering for ${v.covering_for})` : ""}</span>
                  {v.comment && <p className="text-ink">{v.comment}</p>}
                  <p className="text-xs text-ink-faint">{whenLabel(v.created_at)}</p>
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
  const { crId } = useParams<{ crId: string }>();
  const [tick, setTick] = useState(0);
  return (
    <LineHubFrame title="Change request" crumbs={[{ label: "Change request" }]} onViewer={() => setTick((t) => t + 1)}
      description="A proposed change to line main, with a readable diff and a reason. Nothing changes without a named approver.">
      {(lineId) => <CrBody key={tick} lineId={lineId} crId={crId} tick={tick} />}
    </LineHubFrame>
  );
}

export default function ChangeRequestPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Inner /></Suspense>;
}
