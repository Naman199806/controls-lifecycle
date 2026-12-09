"use client";
/** Line › Improve › Answer accuracy (brief 120). Mounted by app/lines/[id]/accuracy/page.tsx once the lead adds the
 *  route and its "accuracy" sub-page in features/lines/tabs.ts (see PR integration notes). */
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, PageHeader } from "@/components/ui/primitives";
import { AccuracyPanel } from "@/features/accuracy/accuracy-panel";
import { LineTabs } from "@/features/lines/line-tabs";
import { getLine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";

function LineAccuracyInner() {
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
        { label: "Answer accuracy" },
      ]} />
      <PageHeader eyebrow={line.name} title="Answer accuracy"
        description="How often answers on this line were right, and how often every cited rung, manual page and part checked out against your files."
        actions={!API_CONFIGURED ? <Badge tone="info">Sample data</Badge> : undefined} />
      <LineTabs lineId={line.id} />
      <AccuracyPanel lineId={line.id} />
    </div>
  );
}

export default function LineAccuracyPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LineAccuracyInner /></Suspense>;
}
