"use client";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, PageHeader } from "@/components/ui/primitives";
import { getLine, getPlant, listMachines } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { LineTabs } from "@/features/lines/line-tabs";
import { getLineLive } from "@/features/live/api";
import { LiveLineView } from "@/features/live/live-view";
import { POLL_MS } from "@/features/live/logic";
import { usePoll } from "@/features/live/use-poll";
import { API_CONFIGURED } from "@/lib/api";

function UpdatedNote({ paused, updatedAt }: { paused: boolean; updatedAt: number | null }) {
  if (paused) return <Badge tone="neutral">Paused while this tab is hidden</Badge>;
  if (updatedAt == null) return null;
  return (
    <span className="text-xs text-ink-muted" aria-live="polite">
      Updated {new Date(updatedAt).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })} · every {POLL_MS / 1000} s
    </span>
  );
}

function LineLiveInner() {
  const { id } = useParams<{ id: string }>();
  const focusMachine = useSearchParams().get("machine");   // from the machine hub's Live tab
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    // Mock mode animates the line's own machines; with an API the live endpoint lists them.
    const machines = API_CONFIGURED ? [] : await listMachines(id);
    return { line, plant: await getPlant(line.plant_id), machines };
  }, [id]);
  const lineName = ctx.data?.line.name ?? "";
  const mockMachines = ctx.data?.machines;
  const live = usePoll(() => (lineName ? getLineLive(id, lineName, 4, mockMachines) : Promise.resolve(null)), POLL_MS,
    [id, lineName, mockMachines?.length ?? 0]);

  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant } = ctx.data;
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` },
        { label: line.name, href: `/lines/${encodeURIComponent(line.id)}` },
        { label: "Live" },
      ]} />
      <PageHeader eyebrow={plant.name} title={`${line.name} · Live`}
        description="What each machine is doing right now and why it stopped, from the OPC UA and MQTT collectors. Read-only: nothing is sent to the line."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {!API_CONFIGURED && <Badge tone="info">Simulated line</Badge>}
            <UpdatedNote paused={live.paused} updatedAt={live.updatedAt} />
          </div>
        } />
      <LineTabs lineId={line.id} />
      {live.error != null && <div className="mb-4"><ErrorNotice error={live.error} /></div>}
      {live.data ? <LiveLineView data={live.data} focusMachine={focusMachine} />
        : live.error == null ? <SkeletonRows rows={6} label="Loading live status" /> : null}
    </div>
  );
}

export default function LineLivePage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LineLiveInner /></Suspense>;
}
