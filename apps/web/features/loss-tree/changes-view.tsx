"use client";
/** Changes to the loss tree and map after go-live (brief 213): Production and Quality both approve, with the re-rolled numbers. */
import { useState } from "react";
import { Badge, Button, Card, CardHeader, EmptyState, Input } from "@/components/ui/primitives";
import { ErrorNotice } from "@/components/ui/error-notice";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { loss, LOSS_USE_API } from "./api";
import { errText, PreviewTable, StatusBadge } from "./bits";
import { ErrorLine } from "./error-line";
import type { Change, Overview } from "./types";

const TEAM_TONE = { pending: "neutral", approved: "success", rejected: "danger", changes: "accent" } as const;
const TEAM_LABEL = { pending: "Waiting", approved: "Approved", rejected: "Rejected", changes: "Asked for changes" } as const;

export function ChangesView({ plantId, overview, reload }: { plantId: string; overview: Overview; reload: () => void }) {
  const list = useLoad(() => loss.changes(plantId), [plantId, overview.tree.version, overview.open_changes]);
  const [err, setErr] = useState("");
  if (list.error != null) return <ErrorNotice error={list.error} />;
  if (!list.data) return <SkeletonRows rows={4} label="Loading changes" />;
  if (list.data.length === 0) return <EmptyState title="No changes" body={overview.tree.live ? "A change to the loss tree or fault map appears here until Production and Quality have both answered." : "Before go-live the tree and map are edited directly. After you set the tree live, changes are listed here for approval."} />;
  return (
    <div className="space-y-3" data-testid="loss-changes">
      {err && <ErrorLine text={err} />}
      {list.data.map((c) => <ChangeCard key={c.id} c={c} mine={new Set(overview.my_team_ids)} admin={overview.is_admin} onError={setErr} onDone={() => { list.reload(); reload(); }} />)}
    </div>
  );
}

function ChangeCard({ c, mine, admin, onError, onDone }: { c: Change; mine: Set<string>; admin: boolean; onError: (s: string) => void; onDone: () => void }) {
  const [comment, setComment] = useState("");
  const act = async (fn: () => Promise<unknown>) => { onError(""); try { await fn(); setComment(""); onDone(); } catch (e) { onError(errText(e)); } };
  return (
    <Card data-testid="loss-change" data-ref={c.ref} data-status={c.status}>
      <CardHeader title={<span>{c.ref} · {c.title}</span>} subtitle={`${c.target === "tree" ? "Loss tree" : "Fault map"} · asked by ${c.requested_by_name}`} actions={<StatusBadge status={c.status} />} />
      <div className="space-y-3 px-4 pb-4">
        {c.reason && <p className="text-sm text-ink"><span className="text-ink-muted">Why: </span>{c.reason}</p>}
        {c.preview && <PreviewTable pv={c.preview} />}
        {c.teams.length > 0 && (
          <ul className="space-y-1" aria-label="Teams that approve">
            {c.teams.map((t) => (
              <li key={t.team_id} className="flex flex-wrap items-center gap-2 text-sm" data-team={t.name} data-state={t.state}>
                <span className="w-24 font-medium text-ink">{t.name}</span><Badge tone={TEAM_TONE[t.state]}>{TEAM_LABEL[t.state]}</Badge>
                {t.by_name && <span className="text-ink-muted">{t.by_name}{t.comment ? `: ${t.comment}` : ""}</span>}
                {c.status === "in_review" && t.state === "pending" && (!LOSS_USE_API || mine.has(t.team_id) || admin) && (
                  <span className="ml-auto flex flex-wrap items-center gap-1">
                    <Button size="sm" variant="primary" aria-label={`Approve for ${t.name}`} onClick={() => void act(() => loss.decide(c.id, t.team_id, t.name, "approve"))}>Approve</Button>
                    <Button size="sm" aria-label={`Reject for ${t.name}`} disabled={!comment.trim()} onClick={() => void act(() => loss.decide(c.id, t.team_id, t.name, "reject", comment))}>Reject</Button>
                  </span>)}
              </li>))}
          </ul>)}
        {c.status === "in_review" && <Input aria-label={`Reason to reject ${c.ref}`} placeholder="A reason, needed to reject" value={comment} onChange={(e) => setComment(e.target.value)} maxLength={2000} />}
        {c.status === "draft" && <div className="flex gap-2"><Button variant="primary" onClick={() => void act(() => loss.submit(c.id))}>Send for approval</Button></div>}
        {["draft", "in_review", "changes_requested"].includes(c.status) && <Button size="sm" variant="ghost" onClick={() => void act(() => loss.withdraw(c.id))}>Withdraw</Button>}
        {c.status === "published" && <p className="text-xs text-ink-muted">Published {c.published_at ? new Date(c.published_at).toLocaleString() : ""}. Every version of the tree is kept.</p>}
      </div>
    </Card>
  );
}
