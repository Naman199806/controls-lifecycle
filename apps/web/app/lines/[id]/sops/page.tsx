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
import { listSops } from "@/features/sops/api";
import { SopSkillsNav } from "@/features/sops/bits";
import { SopList } from "@/features/sops/sop-list";
import { API_CONFIGURED } from "@/lib/api";

function LineSopsInner() {
  const { id } = useParams<{ id: string }>();
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    return { line, plant: await getPlant(line.plant_id) };
  }, [id]);
  const list = useLoad(() => listSops(id), [id]);
  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant } = ctx.data;
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` },
        { label: line.name, href: `/lines/${encodeURIComponent(line.id)}` },
        { label: "SOPs" },
      ]} />
      <PageHeader eyebrow={plant.name} title={`${line.name} · SOPs and one-point lessons`}
        description="Short procedures and one-point lessons written from fixed breakdowns, so the fix stays when the person who found it goes home. AI drafts and cites; fixed safety rules check every one; a person approves."
        actions={!API_CONFIGURED ? <Badge tone="info">Sample data</Badge> : undefined} />
      <LineTabs lineId={line.id} />
      <SopSkillsNav lineId={line.id} />
      {list.error != null ? <ErrorNotice error={list.error} />
        : !list.data ? <SkeletonRows rows={6} label="Loading SOPs" />
        : <SopList lineId={line.id} items={list.data} />}
    </div>
  );
}

export default function LineSopsPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LineSopsInner /></Suspense>;
}
