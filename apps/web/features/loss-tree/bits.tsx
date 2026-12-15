"use client";
/** Small shared pieces of the loss tree screens (brief 213). */
import { Badge, Button, Field, Input } from "@/components/ui/primitives";
import { describeError } from "@/components/ui/error-notice";
import { LOSS_USE_API, myName, setMyName } from "./api";
import { BIG_LOSS_LABEL, STATUS_LABEL } from "./logic";
import type { ChangeStatus, Preview } from "./types";

export const errText = (e: unknown): string => describeError(e).message;

export function NameBar() {
  if (!LOSS_USE_API) return <p className="text-xs text-ink-muted">Demo: no sign-in. Approvals are given for each team in turn.</p>;
  return (
    <label className="flex flex-wrap items-center gap-2 text-xs text-ink-muted">
      <span>Posting as</span>
      <input aria-label="Your name" defaultValue={myName()} placeholder="Your name" maxLength={120} onBlur={(e) => setMyName(e.target.value)}
        className="h-8 w-44 rounded-md border border-line-strong bg-surface px-2 text-sm text-ink" />
    </label>
  );
}

const TONE: Record<ChangeStatus, "neutral" | "accent" | "info" | "success" | "danger"> = {
  draft: "neutral", in_review: "info", approved: "accent", published: "success", rejected: "danger", changes_requested: "accent", withdrawn: "neutral",
};
export const StatusBadge = ({ status }: { status: ChangeStatus }) => <Badge tone={TONE[status]}>{STATUS_LABEL[status]}</Badge>;

/** The before/after numbers of re-rolling the last 90 days: what approvers read first. */
export function PreviewTable({ pv }: { pv: Preview }) {
  const shown = pv.rows.filter((r) => r.before !== 0 || r.after !== 0);
  return (
    <div data-testid="reroll-preview" className="space-y-2">
      <p className="text-sm text-ink">
        Past {pv.days} days re-counted with this change: <strong>{pv.stops_moved}</strong> of {pv.stops} stops move ({Math.round(pv.minutes_moved)} min). Availability losses go from{" "}
        <strong>{Math.round(pv.availability_loss_before)}</strong> to <strong>{Math.round(pv.availability_loss_after)}</strong> min.
      </p>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[26rem] text-left text-sm" aria-label="Minutes by big loss before and after">
          <thead><tr className="border-b border-line text-xs text-ink-muted"><th className="py-1.5 pr-3 font-medium">Loss</th><th className="py-1.5 pr-3 text-right font-medium">Before (min)</th><th className="py-1.5 pr-3 text-right font-medium">After (min)</th><th className="py-1.5 text-right font-medium">Change</th></tr></thead>
          <tbody>{shown.length === 0 && <tr><td colSpan={4} className="py-2 text-ink-muted">No stops in the last {pv.days} days to re-count.</td></tr>}
            {shown.map((r) => (
              <tr key={r.loss} className="border-b border-line last:border-0" data-loss={r.loss}>
                <td className="py-1.5 pr-3 text-ink">{BIG_LOSS_LABEL[r.loss] ?? r.label}</td>
                <td className="py-1.5 pr-3 text-right tabular-nums">{Math.round(r.before)}</td>
                <td className="py-1.5 pr-3 text-right tabular-nums">{Math.round(r.after)}</td>
                <td className={`py-1.5 text-right tabular-nums ${r.change === 0 ? "text-ink-muted" : r.change > 0 ? "text-warning" : "text-success"}`}>{r.change > 0 ? "+" : ""}{Math.round(r.change)}</td>
              </tr>))}</tbody>
        </table>
      </div>
      <p className="text-xs text-ink-faint">{pv.source}</p>
    </div>
  );
}

/** A "why" box plus title for a change after go-live. */
export function ProposeFields({ title, setTitle, why, setWhy }: { title: string; setTitle: (v: string) => void; why: string; setWhy: (v: string) => void }) {
  return (
    <div className="space-y-2">
      <Field label="What are you changing?"><Input aria-label="Change title" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} /></Field>
      <Field label="Why? Production and Quality read this first"><textarea aria-label="Reason for the change" value={why} onChange={(e) => setWhy(e.target.value)} rows={2} maxLength={2000} className="w-full rounded-md border border-line-strong bg-surface p-2 text-sm text-ink focus:border-accent focus:outline-none" /></Field>
    </div>
  );
}
export { Button };
