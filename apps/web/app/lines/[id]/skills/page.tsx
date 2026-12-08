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
import { getMatrix } from "@/features/sops/api";
import { SopSkillsNav } from "@/features/sops/bits";
import { SkillsMatrix } from "@/features/sops/skills-matrix";
import { API_CONFIGURED } from "@/lib/api";

function LineSkillsInner() {
  const { id } = useParams<{ id: string }>();
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    return { line, plant: await getPlant(line.plant_id) };
  }, [id]);
  const m = useLoad(() => getMatrix(id), [id]);
  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant } = ctx.data;
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` },
        { label: line.name, href: `/lines/${encodeURIComponent(line.id)}` },
        { label: "Skills" },
      ]} />
      <PageHeader eyebrow={plant.name} title={`${line.name} · Skills matrix`}
        description="Who on this line can fix what, per shift. Skills come from the machines and their fault codes; evidence (incidents fixed, SOP sign-offs) proposes a level; a supervisor confirms it."
        actions={!API_CONFIGURED ? <Badge tone="info">Sample data</Badge> : undefined} />
      <LineTabs lineId={line.id} />
      <SopSkillsNav lineId={line.id} />
      {m.error != null ? <ErrorNotice error={m.error} />
        : !m.data ? <SkeletonRows rows={8} label="Loading skills" />
        : <SkillsMatrix m={m.data} onChange={m.reload} />}
    </div>
  );
}

export default function LineSkillsPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LineSkillsInner /></Suspense>;
}
