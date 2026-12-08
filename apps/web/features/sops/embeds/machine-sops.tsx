"use client";
/**
 * MachineSops (brief 108): the approved SOPs and one-point lessons of one machine, for its Knowledge tab.
 * Fault-code SOPs first. Four states: loading, empty, error, data.
 */
import Link from "next/link";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Card, CardHeader, EmptyState, Skeleton } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { machineSops } from "../api";
import { KIND_LABEL, sopsHref } from "../logic";
import { machineSopRows } from "./logic";

export function MachineSops({ machineId, lineId }: { machineId: string; lineId?: string | null }) {
  const got = useLoad(() => machineSops(machineId), [machineId]);
  return (
    <Card>
      <CardHeader title="SOPs for this machine" subtitle="Approved procedures and one-point lessons. Fault-code SOPs open from troubleshoot and incidents." />
      {got.error != null ? <div className="px-4 py-3"><ErrorNotice error={got.error} /></div>
        : !got.data ? <div className="space-y-2 px-4 py-3" aria-busy="true"><Skeleton className="h-5 w-2/3" /><Skeleton className="h-5 w-1/2" /></div>
        : got.data.length === 0 ? (
          <EmptyState title="No approved SOPs yet"
            body="Write one from a resolved incident, or start one on the line's SOP page."
            action={lineId ? <Link className="text-sm font-medium text-accent-strong hover:underline" href={sopsHref(lineId)}>Open line SOPs</Link> : undefined} />
        ) : (
          <ul className="divide-y divide-line" aria-label="Approved SOPs for this machine">
            {machineSopRows(got.data).map((x) => (
              <li key={x.id} className="flex flex-wrap items-center gap-2 px-4 py-2.5 text-sm">
                <Badge tone={x.fault_code ? "accent" : "neutral"}>{x.fault_code ? `Fault ${x.fault_code}` : KIND_LABEL[x.kind]}</Badge>
                <Link className="font-medium text-ink hover:underline" href={x.href}>{x.title}</Link>
                <span className="text-xs text-ink-muted">v{x.version}</span>
                <Link className="ml-auto inline-flex h-10 items-center text-xs font-medium text-accent-strong hover:underline md:h-auto" href={x.phone_href}>Start</Link>
              </li>
            ))}
          </ul>
        )}
    </Card>
  );
}
