"use client";
/** Line › Performance › Line story (brief 104): the manager's view of a line. KPIs and the story behind them. */
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { PageHeader } from "@/components/ui/primitives";
import { LineStory } from "@/features/home/line-story";
import { LineTabs } from "@/features/lines/line-tabs";
import { getLine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";

function Inner() {
  const { id } = useParams<{ id: string }>();
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    return { line, plant: await getPlant(line.plant_id).catch(() => null) };
  }, [id]);
  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant } = ctx.data;
  return (
    <div className="mx-auto max-w-[1400px]">
      <PageHeader eyebrow={plant?.name ?? line.name} title={`${line.name}: line story`}
        description="How the line did this week, why, and what is being done about it." />
      <LineTabs lineId={line.id} />
      <LineStory lineId={line.id} lineName={line.name} />
    </div>
  );
}

export default function LineStoryPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Inner /></Suspense>;
}
