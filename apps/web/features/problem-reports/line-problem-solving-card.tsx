"use client";
/** For the line page (apps/web/app/lines/[id]/page.tsx, lead-owned: see the PR's integration notes): open long-term
 *  actions from problem-solving reports and the recurring problems still being worked. */
import Link from "next/link";
import { Badge, Card, CardHeader, Skeleton } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { getLineProblemSolving } from "./api";

export function LineProblemSolvingCard({ lineId }: { lineId: string }) {
  const { data, error } = useLoad(() => getLineProblemSolving(lineId), [lineId]);
  if (error) return null;      // a side panel: the line page works without it
  return (
    <Card>
      <CardHeader title="Problem solving" subtitle="Open permanent fixes and recurring problems from 3D / 8D reports" />
      {!data ? <div className="space-y-2 px-4 py-3"><Skeleton className="h-4 w-2/3" /><Skeleton className="h-4 w-1/2" /></div> : (
        <div className="space-y-3 px-4 py-3 text-sm">
          {data.recurrences.map((x) => (
            <Link key={x.report_id} href={x.href} className="block rounded-md bg-accent-soft px-3 py-2 text-ink hover:underline">
              <Badge tone="accent">Recurring</Badge> {x.title}
              <span className="block text-xs text-ink-muted">{x.message}</span>
            </Link>
          ))}
          {data.open_long_term_actions.length === 0 && data.recurrences.length === 0 && (
            <p className="text-ink-muted">No open long-term actions.</p>
          )}
          <ul className="divide-y divide-line">
            {data.open_long_term_actions.map((a) => (
              <li key={`${a.report_id}-${a.id}`} className="py-2">
                <Link href={a.report_href} className="font-medium text-ink hover:underline">{a.title}</Link>
                <span className="block text-xs text-ink-muted">
                  {a.owner ?? "No owner"} · {a.due_on ? `due ${a.due_on}` : "no due date"} · {a.kind.toUpperCase()}: {a.report_title}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Card>
  );
}
