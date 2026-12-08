"use client";
/** Machine › Troubleshoot › Incidents (brief 103): this machine's incidents, newest first. */
import Link from "next/link";
import { Suspense } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, EmptyState } from "@/components/ui/primitives";
import { listIncidents } from "@/features/incidents/api";
import { OpenIncidentLink } from "@/features/incidents/open-incident-link";
import { MachinePage } from "@/features/machines/machine-page";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";

function IncidentRows({ machineId }: { machineId: string }) {
  const { data, error } = useLoad(() => listIncidents({ machineId }), [machineId]);
  if (error != null) return <ErrorNotice error={error} />;
  if (!data) return <SkeletonRows rows={4} label="Loading incidents" />;
  const items = [...data.items].sort((a, b) => b.started_at.localeCompare(a.started_at));
  if (!items.length) {
    return <EmptyState title="No incidents on this machine" body="When it breaks down, open an incident to keep every check, try and handover in one record."
      action={<OpenIncidentLink machineId={machineId} source="machine" size="md" />} />;
  }
  return (
    <ul className="divide-y divide-line rounded-lg border border-line bg-surface shadow-card">
      {items.map((i) => (
        <li key={i.id}>
          <Link href={`/incidents/${encodeURIComponent(i.id)}`} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3 hover:bg-surface-sunken focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent">
            <span className="min-w-0 flex-1 text-sm font-medium text-ink">{i.title}</span>
            {i.fault_code && <span className="font-mono text-[13px] text-ink-muted">{i.fault_code}</span>}
            <Badge tone={i.status === "open" ? "danger" : i.status === "monitoring" ? "info" : "neutral"}>{i.status}</Badge>
            <span className="text-xs text-ink-muted tabular-nums">{new Date(i.started_at).toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" })}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

export default function MachineIncidentsPage() {
  return (
    <Suspense fallback={<SkeletonRows rows={4} />}>
      <MachinePage title="Incidents" description="Every breakdown on this machine, with what was tried and what fixed it."
        action={(m) => <OpenIncidentLink machineId={m.id} source="machine" size="md" />}>
        {({ machine }) => <IncidentRows machineId={machine.id} />}
      </MachinePage>
    </Suspense>
  );
}
