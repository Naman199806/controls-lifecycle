"use client";
import dynamic from "next/dynamic";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, PageHeader } from "@/components/ui/primitives";
import { AskView } from "@/features/line-assistant/ask-view";
import { getLine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { LineTabs } from "@/features/lines/line-tabs";
import { API_CONFIGURED } from "@/lib/api";

const RecentSource = dynamic(() => import("@/features/data-source/recent-source"), { loading: () => null });   // brief 373: its own fallback, or the page blanks while it loads

function LineAskInner() {
  const { id } = useParams<{ id: string }>();
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    return { line, plant: await getPlant(line.plant_id) };
  }, [id]);

  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant } = ctx.data;
  const lineHref = `/lines/${encodeURIComponent(line.id)}`;
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` },
        { label: line.name, href: lineHref },
        { label: "Ask" },
      ]} />
      <PageHeader eyebrow={line.name} title="Ask the line"
        description="Ask about KPIs, stops, faults, process drift, spares and proposals. Answers come from this line's data, and every number links to its source. AI explains; fixed rules and a person decide."
        actions={!API_CONFIGURED ? <Badge tone="info">Sample data</Badge> : undefined} />
      <LineTabs lineId={line.id} />
      <RecentSource lineId={line.id} days={7} />
      <AskView lineId={line.id} lineName={line.name} />
    </div>
  );
}

export default function LineAskPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LineAskInner /></Suspense>;
}
