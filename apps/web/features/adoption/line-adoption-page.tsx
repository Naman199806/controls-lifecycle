"use client";
/** Line › Improve › Adoption (brief 148). Mounted by app/lines/[id]/adoption/page.tsx once the lead adds the route and
 *  its "adoption" sub-page in features/lines/tabs.ts (see PR integration notes). */
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, PageHeader } from "@/components/ui/primitives";
import { AdoptionPanel } from "@/features/adoption/adoption-panel";
import { LineTabs } from "@/features/lines/line-tabs";
import { getLine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";

function LineAdoptionInner() {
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
        { label: "Adoption" },
      ]} />
      <PageHeader eyebrow={line.name} title="Adoption"
        description="Are people using Racklore when this line stops? Counted per shift, day, channel and role from records you already keep."
        actions={!API_CONFIGURED ? <Badge tone="info">Sample data</Badge> : undefined} />
      <LineTabs lineId={line.id} />
      <AdoptionPanel lineId={line.id} />
    </div>
  );
}

export default function LineAdoptionPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LineAdoptionInner /></Suspense>;
}
