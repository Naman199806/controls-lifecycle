"use client";
/** Accuracy per line (brief 120): share of answers marked right, share with every citation verified, weekly trend,
 *  and the evidence for the pilot criterion "cited answers verified". Numbers come from the server. */
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Card, CardHeader, EmptyState, Stat } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getLineAccuracy } from "./api";
import { DIRECTION_LABEL, barWidth, pct, pilotEvidenceLine, weekLabel, weekSummary } from "./logic";
import type { LineAccuracy } from "./types";

function Bar({ value, label }: { value: number | null; label: string }) {
  return (
    <div className="flex items-center gap-2">
      <span className="w-20 shrink-0 text-xs text-ink-muted">{label}</span>
      <div className="h-2 flex-1 rounded-full bg-surface-sunken" aria-hidden>
        <div className="h-2 rounded-full bg-accent" style={{ width: `${barWidth(value)}%` }} />
      </div>
      <span className="w-10 shrink-0 text-right text-xs tabular-nums text-ink">{pct(value)}</span>
    </div>
  );
}

export function AccuracyView({ a }: { a: LineAccuracy }) {
  if (!a.answers) {
    return <EmptyState title="No cited answers on this line yet"
      body="When a technician asks about a fault, each cited rung, manual page and part is checked here, and their right or wrong verdicts build this line's accuracy." />;
  }
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Stat label="Marked right" value={pct(a.share_right)} hint={`${a.right} of ${a.rated} rated`} tone="accent" />
        <Stat label="Every citation verified" value={pct(a.share_verified)} hint={`${a.all_verified} of ${a.answers} answers`} />
        <Stat label="Marked wrong" value={a.wrong} hint={`${a.partly} partly right`} tone={a.wrong ? "danger" : undefined} />
        <Stat label="Answers checked" value={a.answers} hint={`last ${a.weeks} weeks`} />
      </div>
      <Card>
        <CardHeader title="Week by week" subtitle={DIRECTION_LABEL[a.direction]}
          actions={<Badge tone="info">Rule-checked</Badge>} />
        <ol className="divide-y divide-line">
          {[...a.trend].reverse().map((w) => (
            <li key={w.period} className="space-y-1.5 px-4 py-3">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="text-sm font-medium text-ink">Week of {weekLabel(w.period)}</span>
                <span className="text-xs text-ink-muted">{weekSummary(w)}</span>
              </div>
              <Bar value={w.share_right} label="Right" />
              <Bar value={w.share_verified} label="Verified" />
            </li>
          ))}
        </ol>
      </Card>
      <Card className="px-4 py-3">
        <h2 className="text-sm font-semibold text-ink">Pilot success criterion</h2>
        <p className="mt-1 text-sm text-ink">{a.pilot_evidence.label}</p>
        <p className="mt-1 text-sm text-ink-muted">{pilotEvidenceLine(a)}</p>
        <p className="mt-2 text-xs text-ink-faint">{a.headline} Source: {a.source}</p>
      </Card>
    </div>
  );
}

export function AccuracyPanel({ lineId, weeks = 12 }: { lineId: string; weeks?: number }) {
  const res = useLoad(() => getLineAccuracy(lineId, weeks), [lineId, weeks]);
  if (res.error != null) return <ErrorNotice error={res.error} />;
  if (!res.data) return <SkeletonRows rows={4} label="Loading accuracy" />;
  return <AccuracyView a={res.data} />;
}
