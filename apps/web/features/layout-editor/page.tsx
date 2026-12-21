"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, PageHeader } from "@/components/ui/primitives";
import { LineTabs } from "@/features/lines/line-tabs";
import { getLine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import { openEditor } from "./api";
import { LayoutEditor } from "./editor";

/** /lines/{id}/layout-editor (brief 311): correct the line's drawing and publish it. */
function LayoutEditorInner() {
  const { id } = useParams<{ id: string }>();
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    return { line, plant: await getPlant(line.plant_id) };
  }, [id]);
  const data = useLoad(() => openEditor(id), [id]);

  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant } = ctx.data;
  return (
    <div className="mx-auto max-w-7xl">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` },
        { label: line.name, href: `/lines/${encodeURIComponent(line.id)}` },
        { label: "Layout editor" },
      ]} />
      <PageHeader eyebrow={line.name} title="Layout editor"
        description="The line drawn to scale. Correct the machine footprints, conveyors, zones and links, then publish."
        actions={!API_CONFIGURED ? <Badge tone="info">Sample data</Badge> : undefined} />
      <LineTabs lineId={line.id} />
      {data.error != null ? <ErrorNotice error={data.error} />
        : !data.data ? <SkeletonRows rows={8} label="Loading the layout" />
        : <LayoutEditor key={id} lineId={id} initial={data.data} />}
    </div>
  );
}

export default function LayoutEditorPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LayoutEditorInner /></Suspense>;
}
