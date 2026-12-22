"use client";
/** Admin › Pilot command (brief 306): every pilot with its worst risk and go / no-go. Platform admins only. */
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, ButtonLink, Card, CardHeader, EmptyState, PageHeader } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import { listPilotCommand } from "./api";
import { DECISION_LABEL, DECISION_TONE, RAG_LABEL, RAG_TONE, sortItems } from "./logic";

export function PilotCommandList() {
  const { data, error, reload } = useLoad(listPilotCommand, []);
  const items = data ? sortItems(data) : [];
  return (
    <div className="mx-auto max-w-7xl space-y-4">
      <PageHeader eyebrow="Admin" title="Pilot command"
        description="Is each pilot healthy and on track, from our own records, without asking the plant."
        actions={!API_CONFIGURED ? <Badge tone="info">Sample data</Badge> : undefined} />
      {error ? (
        <div className="space-y-2">
          <ErrorNotice error={error} />
          <Button size="sm" className="min-h-11 md:min-h-0" onClick={reload}>Try again</Button>
        </div>
      ) : null}
      {!data && !error && <SkeletonRows rows={4} />}
      {data && (
        <Card>
          <CardHeader title="Pilots" subtitle="Running first, worst first. Open one for the whole page." />
          {!items.length && (
            <div className="p-4"><EmptyState title="No pilots yet" body="A pilot shows here once its pilot plan is active." /></div>
          )}
          <ul className="divide-y divide-line">
            {items.map((p) => (
              <li key={p.plan_id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
                <Badge tone={RAG_TONE[p.status]}>{RAG_LABEL[p.status]}</Badge>
                <div className="min-w-0 flex-1">
                  <div className="text-sm font-medium text-ink">{p.plant} · {p.line}</div>
                  <div className="text-xs text-ink-muted">
                    {p.tenant} · {p.ended ? "finished" : `week ${p.week} of ${p.weeks_total}`}
                    {p.top_risk ? ` · ${p.top_risk}` : ""}
                  </div>
                </div>
                <span className="flex items-center gap-2 text-xs text-ink-muted">
                  Go / no-go <Badge tone={DECISION_TONE[p.decision]}>{DECISION_LABEL[p.decision]}</Badge>
                </span>
                <ButtonLink size="sm" className="min-h-11 md:min-h-0" href={`/admin/pilot-command/${encodeURIComponent(p.plan_id)}`}
                  aria-label={`Open ${p.plant}, ${p.line}`}>Open</ButtonLink>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}
