"use client";
/** /lines/{id}/changeovers: the changeover log, step times and SMED checks of one line (brief 216). */
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, PageHeader } from "@/components/ui/primitives";
import { isSampleMode } from "@/features/changeovers/api";
import { ChangeoverPage } from "@/features/changeovers/changeover-page";
import { LineTabs } from "@/features/lines/line-tabs";
import { getLine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";

function LineChangeoversInner() {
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
        { label: "Changeovers" },
      ]} />
      <PageHeader eyebrow={line.name} title="Changeovers"
        description="Every changeover's real time, which steps ran long, and whether the work to shorten them is paying off."
        actions={isSampleMode() ? <Badge tone="info">Sample data</Badge> : undefined} />
      <LineTabs lineId={line.id} />
      <ChangeoverPage lineId={line.id} />
    </div>
  );
}

export default function LineChangeoversPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LineChangeoversInner /></Suspense>;
}
