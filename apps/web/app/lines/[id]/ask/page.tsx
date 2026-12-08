"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, PageHeader } from "@/components/ui/primitives";
import { AskView } from "@/features/line-assistant/ask-view";
import { getLine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";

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
  const link = "text-sm font-medium underline underline-offset-2 hover:text-ink";
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` },
        { label: line.name, href: lineHref },
        { label: "Ask" },
      ]} />
      <PageHeader eyebrow={plant.name} title={`${line.name} · Ask`}
        description="Ask about KPIs, stops, faults, process drift, spares and proposals. Answers come from this line's data, and every number links to its source. AI explains; fixed rules and a person decide."
        actions={
          <span className="flex items-center gap-3">
            {!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}
            <Link className={link} href={`${lineHref}/kpis`}>KPIs</Link>
            <Link className={link} href={`${lineHref}/proposals`}>Improvements</Link>
          </span>
        } />
      <AskView lineId={line.id} lineName={line.name} />
    </div>
  );
}

export default function LineAskPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LineAskInner /></Suspense>;
}
