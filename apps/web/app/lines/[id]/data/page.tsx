"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, PageHeader } from "@/components/ui/primitives";
import { LineTabs } from "@/features/lines/line-tabs";
import { SAMPLE_MODE } from "@/features/line-data/api";
import { LineDataView, ReadOnlyBadge } from "@/features/line-data/data-view";
import { getLine, getPlant, listMachines } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";

/** /lines/{id}/data: connect this line's data, map tags to its machines, and check it is healthy. */
function LineDataInner() {
  const { id } = useParams<{ id: string }>();
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    const [plant, machines] = await Promise.all([getPlant(line.plant_id), listMachines(id)]);
    return { line, plant, machines: machines.map((m) => ({ id: m.id, name: m.name })) };
  }, [id]);
  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant, machines } = ctx.data;
  return (
    <div className="mx-auto max-w-[1100px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` },
        { label: line.name, href: `/lines/${encodeURIComponent(line.id)}` },
        { label: "Data" },
      ]} />
      <PageHeader eyebrow={line.name} title="Connect the line's data"
        description="Connect a source, pick the tags for each machine, watch live values, and see what the data gives you before you trust a KPI."
        actions={<div className="flex flex-wrap items-center gap-2"><ReadOnlyBadge />{SAMPLE_MODE && <Badge tone="info">Sample data</Badge>}</div>} />
      <LineTabs lineId={line.id} />
      <LineDataView lineId={line.id} lineName={line.name} machines={machines} />
    </div>
  );
}

export default function LineDataPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LineDataInner /></Suspense>;
}
