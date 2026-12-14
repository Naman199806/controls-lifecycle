"use client";
/** Plant-wide screens for projects (brief 201): the plant's list (every line and plant-wide ones such as an annual shutdown)
 *  and one project opened from anywhere, for example from a ticket's side panel. */
import { useSearchParams } from "next/navigation";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, EmptyState, PageHeader } from "@/components/ui/primitives";
import { getLine, getPlant, listLines, listPlants } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getProject, PROJECTS_USE_API } from "./api";
import { ProjectDetailView } from "./project-detail";
import { ProjectsPage } from "./projects-page";

const enc = encodeURIComponent;

export function PlantProjectsPage() {
  const wanted = useSearchParams().get("plant");
  const ctx = useLoad(async () => {
    const plant = wanted ? await getPlant(wanted) : (await listPlants())[0];
    return { plant: plant ?? null, lines: plant ? await listLines(plant.id) : [] };
  }, [wanted]);
  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading plant" />;
  const { plant, lines } = ctx.data;
  if (!plant) return <EmptyState title="No plant yet" body="Add a plant and a line first, then plan projects on them." />;
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[{ label: "Plants", href: "/plants" }, { label: plant.name, href: `/plants/${enc(plant.id)}` }, { label: "Projects" }]} />
      <PageHeader eyebrow={plant.name} title="Projects"
        description="Plan work as boards, tables and timelines: a shutdown across lines, a changeover upgrade, a CAPA, a line install. Everyone in the plant can see them; members and admins edit."
        actions={!PROJECTS_USE_API ? <Badge tone="info">Sample data</Badge> : undefined} />
      {lines.length === 0 ? <EmptyState title="Add a line first" body="A project belongs to a line (plant-wide ones are anchored to one). Add a line, then come back." />
        : <ProjectsPage lineId={lines[0].id} plantId={plant.id} initialScope="plant" />}
    </div>
  );
}

export function ProjectAnywhere({ projectId }: { projectId: string }) {
  const ctx = useLoad(async () => {
    const project = await getProject(projectId);
    const line = await getLine(project.line_id);
    return { project, line, plant: await getPlant(line.plant_id) };
  }, [projectId]);
  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading project" />;
  const { project, line, plant } = ctx.data;
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[{ label: "Plants", href: "/plants" }, { label: plant.name, href: `/plants/${enc(plant.id)}` },
        { label: "Projects", href: `/projects?plant=${enc(plant.id)}` }, { label: project.title }]} />
      <PageHeader eyebrow={`${plant.name} · ${line.name}`} title={project.title}
        description="Home, board, table and timeline. The result check and payback come from the line's data by fixed rules; a person decides what to do with them." />
      <ProjectDetailView projectId={projectId} />
    </div>
  );
}
