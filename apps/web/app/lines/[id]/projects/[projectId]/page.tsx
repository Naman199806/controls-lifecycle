"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { PageHeader } from "@/components/ui/primitives";
import { LineTabs } from "@/features/lines/line-tabs";
import { getLine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getProject } from "@/features/projects/api";
import { ProjectDetailView } from "@/features/projects/project-detail";

function ProjectInner() {
  const { id, projectId } = useParams<{ id: string; projectId: string }>();
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    const [plant, project] = await Promise.all([getPlant(line.plant_id), getProject(projectId)]);
    return { line, plant, project };
  }, [id, projectId]);
  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading project" />;
  const { line, plant, project } = ctx.data;
  const lineHref = `/lines/${encodeURIComponent(line.id)}`;
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` },
        { label: line.name, href: lineHref },
        { label: "Projects", href: `${lineHref}/projects` },
        { label: project.title },
      ]} />
      <PageHeader eyebrow={line.name} title={project.title}
        description="Result check and payback are computed from the line's data by fixed rules; a person decides what to do with them." />
      <LineTabs lineId={line.id} />
      <ProjectDetailView projectId={projectId} />
    </div>
  );
}

export default function ProjectPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><ProjectInner /></Suspense>;
}
