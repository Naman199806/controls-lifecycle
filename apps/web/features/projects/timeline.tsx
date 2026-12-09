"use client";
/** Milestones on a line per project (brief 124). An ordered list is the accessible content: every milestone reads
 *  "title, due date, state" and its done checkbox is a real, focusable control. The bar above is a visual aid only. */
import { cx } from "@/components/ui/primitives";
import { milestoneState, timelinePositions } from "./logic";
import type { Milestone } from "./types";

export function Timeline({ milestones, onToggle, onRemove, busy }: {
  milestones: Milestone[]; onToggle?: (m: Milestone) => void; onRemove?: (m: Milestone) => void; busy?: boolean;
}) {
  if (milestones.length === 0) return <p className="text-sm text-ink-muted">No milestones yet. Add the steps with dates to see the timeline.</p>;
  const at = new Map(timelinePositions(milestones).map((p) => [p.id, p.at]));
  const ordered = [...milestones].sort((a, b) => a.due_date.localeCompare(b.due_date) || a.id.localeCompare(b.id));
  return (
    <div>
      <div aria-hidden className="relative mx-3 mb-4 mt-2 h-1.5 rounded bg-surface-sunken">
        {ordered.map((m) => (
          <span key={m.id} style={{ left: `${at.get(m.id) ?? 0}%` }}
            className={cx("absolute top-1/2 h-3.5 w-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-surface",
              m.done_on ? "bg-success" : m.overdue ? "bg-danger" : "bg-accent")} />
        ))}
      </div>
      <ol aria-label="Milestones timeline" className="divide-y divide-line rounded-md border border-line">
        {ordered.map((m) => (
          <li key={m.id} className="flex flex-wrap items-center gap-3 px-3 py-2">
            <input type="checkbox" className="h-5 w-5 accent-[var(--color-accent)]" checked={!!m.done_on} disabled={busy || !onToggle}
              aria-label={`${m.title} done`} onChange={() => onToggle?.(m)} />
            <div className="min-w-0 flex-1">
              <p className={cx("text-sm font-medium", m.done_on ? "text-ink-muted line-through" : "text-ink")}>{m.title}</p>
              <p className="text-xs text-ink-muted">Due {m.due_date} · {milestoneState(m)}</p>
            </div>
            {onRemove && <button type="button" className="h-10 rounded-md px-2 text-xs text-ink-muted hover:text-danger md:h-8"
              aria-label={`Remove ${m.title}`} disabled={busy} onClick={() => onRemove(m)}>Remove</button>}
          </li>
        ))}
      </ol>
    </div>
  );
}
