"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, PageHeader } from "@/components/ui/primitives";
import { getIncident } from "@/features/incidents/api";
import { RecordChain } from "@/features/lines/record-chain";
import { IncidentDetail, IncidentHeader } from "@/features/incidents/incident-view";
import { POLL_MS } from "@/features/incidents/logic";
import { usePoll } from "@/features/live/use-poll";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { API_CONFIGURED } from "@/lib/api";
import { useState } from "react";

function Updated({ paused, updatedAt }: { paused: boolean; updatedAt: number | null }) {
  if (paused) return <Badge tone="neutral">Paused while this tab is hidden</Badge>;
  if (updatedAt == null) return null;
  return (
    <span className="text-xs text-ink-muted" aria-live="polite">
      Updated {new Date(updatedAt).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })} · every {POLL_MS / 1000} s
    </span>
  );
}

function IncidentInner() {
  const { id } = useParams<{ id: string }>();
  const [tick, setTick] = useState(0);
  // Polls every 10 s so maintenance and engineering look at the same record; a log entry refreshes at once.
  const poll = usePoll(() => getIncident(id), POLL_MS, [id, tick]);
  const view = poll.data;
  if (!view) {
    return poll.error != null ? <ErrorNotice error={poll.error} /> : <SkeletonRows rows={8} label="Loading incident" />;
  }
  return (
    <div className="mx-auto max-w-[1400px]">
      {/* Brief 143: Plant › Line › Machine › the stop, every level a link up. */}
      <RecordChain lineId={view.line_id} machineId={view.machine_id} tail={[{ label: "Stops", href: "/incidents" }, { label: view.title }]} />
      <PageHeader title={view.title} description={<IncidentHeader view={view} />}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}
            <Updated paused={poll.paused} updatedAt={poll.updatedAt} />
          </div>
        } />
      {poll.error != null && <div className="mb-4"><ErrorNotice error={poll.error} /></div>}
      <IncidentDetail view={view} reload={() => setTick((t) => t + 1)} />
    </div>
  );
}

export default function IncidentPage() {
  return <Suspense fallback={<SkeletonRows rows={8} />}><IncidentInner /></Suspense>;
}
