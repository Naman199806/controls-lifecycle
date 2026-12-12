"use client";
/** Admin › Pilots (brief 147): every live pilot, its week and a red / amber / green status from rules.pilot_week, so the
 *  founder can prepare each weekly call. Platform admins only. */
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, ButtonLink, Card, CardHeader, EmptyState, PageHeader, Stat, Table, Td, Th } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import { listLivePilots } from "./api";
import { RAG_LABEL, RAG_TONE, countByStatus, dayLabel, sortPilots, weekLabel } from "./logic";
import type { PilotWeekListItem } from "./types";

function href(p: PilotWeekListItem): string {
  return `/admin/pilots/${encodeURIComponent(p.plan_id)}`;
}

function Rows({ items }: { items: PilotWeekListItem[] }) {
  return (
    <>
      <div className="hidden md:block">
        <Table>
          <thead><tr><Th>Status</Th><Th>Plant and line</Th><Th>Week</Th><Th>First thing to raise</Th><Th><span className="sr-only">Open</span></Th></tr></thead>
          <tbody>
            {items.map((p) => (
              <tr key={p.plan_id}>
                <Td><Badge tone={RAG_TONE[p.status]}>{RAG_LABEL[p.status]}</Badge></Td>
                <Td><div className="font-medium text-ink">{p.plant}</div><div className="text-xs text-ink-muted">{p.line} · {p.tenant}</div></Td>
                <Td className="tabular-nums"><div>{weekLabel(p)}</div><div className="text-xs text-ink-muted">Day {p.pilot_day} · started {dayLabel(p.start)}</div></Td>
                <Td className="max-w-md text-ink-muted">{p.to_raise ? p.status_reason : "Nothing flagged"}</Td>
                <Td className="text-right"><ButtonLink size="sm" className="min-h-11 md:min-h-0" href={href(p)} aria-label={`Open the check-in for ${p.plant}, ${p.line}`}>Open</ButtonLink></Td>
              </tr>
            ))}
          </tbody>
        </Table>
      </div>
      <ul className="divide-y divide-line md:hidden">
        {items.map((p) => (
          <li key={p.plan_id} className="space-y-1.5 px-4 py-3">
            <div className="flex items-center justify-between gap-2">
              <span className="font-medium text-ink">{p.plant}</span>
              <Badge tone={RAG_TONE[p.status]}>{RAG_LABEL[p.status]}</Badge>
            </div>
            <div className="text-xs text-ink-muted">{p.line} · {weekLabel(p)}, day {p.pilot_day}</div>
            <div className="text-sm text-ink-muted">{p.to_raise ? p.status_reason : "Nothing flagged"}</div>
            <ButtonLink size="sm" href={href(p)} className="w-full min-h-11 md:min-h-0">Open check-in</ButtonLink>
          </li>
        ))}
      </ul>
    </>
  );
}

export function PilotsList() {
  const { data, error, reload } = useLoad(listLivePilots, []);
  const items = data ? sortPilots(data) : [];
  const counts = countByStatus(items);
  return (
    <div className="mx-auto max-w-[1400px] space-y-4">
      <PageHeader eyebrow="Admin" title="Pilots"
        description="Every live pilot and its week, for the weekly call with each plant. Status comes from fixed rules: a criterion off track, a data gap, rejected answers or a drop in use."
        actions={!API_CONFIGURED ? <Badge tone="info">Sample data</Badge> : undefined} />
      {error ? <ErrorNotice error={error} /> : null}
      {data && (
        <div className="grid grid-cols-3 gap-3">
          <Stat label="Needs attention" value={counts.red} tone={counts.red ? "danger" : undefined} />
          <Stat label="Watch" value={counts.amber} tone={counts.amber ? "accent" : undefined} />
          <Stat label="On track" value={counts.green} />
        </div>
      )}
      <Card>
        <CardHeader title="Live pilots" subtitle="Red first. Open one for the one-page check-in." />
        {!data && !error && <div className="p-4"><SkeletonRows rows={4} /></div>}
        {error && !data ? <div className="p-4"><button type="button" className="text-sm text-accent-strong underline" onClick={reload}>Try again</button></div> : null}
        {data && !items.length && (
          <div className="p-4">
            <EmptyState title="No live pilots" body="A pilot shows here once its IT review is approved and its 30-day clock starts." />
          </div>
        )}
        {items.length > 0 && <Rows items={items} />}
      </Card>
    </div>
  );
}
