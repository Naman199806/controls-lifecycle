"use client";
/** /migrate/{id}: one migration project, its progress and steps. */
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, PageHeader } from "@/components/ui/primitives";
import { getProgress, listSteps } from "@/features/migration/center-api";
import { ProjectView } from "@/features/migration/project-view";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";

function MigrationProjectInner() {
  const { id } = useParams<{ id: string }>();
  const data = useLoad(async () => {
    const [progress, steps] = await Promise.all([getProgress(id), listSteps(id)]);
    return { progress, steps };
  }, [id]);
  const p = data.data?.progress.project;
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[{ label: "Migration center", href: "/migrate" }, { label: p?.name ?? "Project" }]} />
      <PageHeader eyebrow={p ? `${p.source_label} · ${p.scope === "line" ? "one line first" : "whole plant"}` : undefined}
        title={p?.name ?? "Migration project"}
        description="Read only toward your systems in every phase: we take copies of exports, the old system stays the system of record during the parallel run, and stopping is just stopping."
        actions={!API_CONFIGURED ? <Badge tone="info">Sample data</Badge> : undefined} />
      {data.error != null ? <ErrorNotice error={data.error} />
        : !data.data ? <SkeletonRows rows={8} label="Loading the project" />
        : <ProjectView progress={data.data.progress} steps={data.data.steps} onChanged={data.reload} />}
    </div>
  );
}

export default function MigrationProjectPage() {
  return <Suspense fallback={<SkeletonRows rows={8} label="Loading the project" />}><MigrationProjectInner /></Suspense>;
}
