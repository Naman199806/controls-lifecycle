"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, PageHeader } from "@/components/ui/primitives";
import { getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { PlantTabs } from "@/features/lines/plant-tabs";
import { ROADMAP_USES_API, getPlantRoadmap } from "@/features/roadmap/api";
import { PlantRollupView, PlantRoadmapExports } from "@/features/roadmap/plant-rollup-view";

function PlantRoadmapInner() {
  const { id } = useParams<{ id: string }>();
  const plant = useLoad(() => getPlant(id), [id]);
  const roll = useLoad(() => getPlantRoadmap(id), [id]);
  if (plant.error != null) return <ErrorNotice error={plant.error} />;
  if (!plant.data) return <SkeletonRows rows={6} label="Loading plant" />;
  const p = plant.data;
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[{ label: "Plants", href: "/plants" }, { label: p.name, href: `/plants/${encodeURIComponent(p.id)}` },
        { label: "Capex roadmap" }]} />
      <PageHeader eyebrow={p.name} title="Obsolescence and capex roadmap · plant roll-up"
        description="The sum of each line's roadmap: its approved scenario, else its newest draft. Plan and approve on the line pages."
        actions={<>{!ROADMAP_USES_API && <Badge tone="info">Sample data</Badge>}<PlantRoadmapExports plantId={p.id} /></>} />
      <PlantTabs plantId={p.id} />
      {roll.error != null ? <ErrorNotice error={roll.error} />
        : !roll.data ? <SkeletonRows rows={6} label="Loading roll-up" />
        : <PlantRollupView data={roll.data} />}
    </div>
  );
}

export default function PlantRoadmapPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><PlantRoadmapInner /></Suspense>;
}
