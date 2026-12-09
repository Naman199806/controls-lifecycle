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
import { PROJECTS_USE_API } from "@/features/projects/api";
import { ProjectsPage } from "@/features/projects/projects-page";

function LineProjectsInner() {
  const { id } = useParams<{ id: string }>();
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    return { line, plant: await getPlant(line.plant_id) };
  }, [id]);
  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant } = ctx.data;
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` },
        { label: line.name, href: `/lines/${encodeURIComponent(line.id)}` },
        { label: "Projects" },
      ]} />
      <PageHeader eyebrow={line.name} title="Projects"
        description="Fixture changes this week, retrofits next year. Each project names the KPI it should move; when it is done, fixed rules compare the line's data before and after and say whether it did."
        actions={!PROJECTS_USE_API ? <Badge tone="info">Sample data</Badge> : undefined} />
      <LineTabs lineId={line.id} />
      <ProjectsPage lineId={line.id} plantId={plant.id} />
    </div>
  );
}

export default function LineProjectsPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LineProjectsInner /></Suspense>;
}
