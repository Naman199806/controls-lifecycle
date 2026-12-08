"use client";
import { useParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, ButtonLink, PageHeader } from "@/components/ui/primitives";
import { LineTabs } from "@/features/lines/line-tabs";
import { getLine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { ROADMAP_USES_API, getLineRoadmap } from "@/features/roadmap/api";
import { plantRoadmapHref } from "@/features/roadmap/logic";
import { RoadmapView } from "@/features/roadmap/roadmap-view";
import type { LineRoadmap } from "@/features/roadmap/types";

function LineRoadmapInner() {
  const { id } = useParams<{ id: string }>();
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    return { line, plant: await getPlant(line.plant_id) };
  }, [id]);
  const load = useLoad(() => getLineRoadmap(id), [id]);
  const [data, setData] = useState<LineRoadmap | null>(null);
  const shown = data ?? load.data;

  useEffect(() => {   // deep link: /lines/{id}/roadmap#{package key} (plant roll-up, top packages)
    if (!shown || typeof window === "undefined" || !window.location.hash) return;
    document.getElementById(window.location.hash.slice(1))?.scrollIntoView({ block: "start" });
  }, [shown]);

  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant } = ctx.data;
  const lineHref = `/lines/${encodeURIComponent(line.id)}`;
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` },
        { label: line.name, href: lineHref },
        { label: "Roadmap" },
      ]} />
      <PageHeader eyebrow={plant.name} title={`${line.name} · Obsolescence and capex roadmap`}
        description="Which controls to migrate, in what order, for how much, and how far risk drops. Fixed rules group the parts, cost them from prices and your estimates, and plan within your yearly budget; a person approves."
        actions={<>
          {!ROADMAP_USES_API && <Badge tone="info">Sample data</Badge>}
          <ButtonLink href={plantRoadmapHref(plant.id)} className="h-10">Plant roll-up</ButtonLink>
        </>} />
      <LineTabs lineId={line.id} />
      {load.error != null ? <ErrorNotice error={load.error} />
        : !shown ? <SkeletonRows rows={6} label="Loading roadmap" />
        : <RoadmapView data={shown} onData={setData} />}
    </div>
  );
}

export default function LineRoadmapPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LineRoadmapInner /></Suspense>;
}
