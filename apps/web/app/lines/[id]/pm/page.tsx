"use client";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, PageHeader } from "@/components/ui/primitives";
import { LineTabs } from "@/features/lines/line-tabs";
import { getLine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { pmView } from "@/features/pm/logic";
import { PmLineView } from "@/features/pm/pm-view";
import { API_CONFIGURED } from "@/lib/api";

function LinePmInner() {
  const { id } = useParams<{ id: string }>();
  const view = pmView(useSearchParams().get("view"));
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
        { label: "Maintenance" },
      ]} />
      <PageHeader eyebrow={plant.name} title={`${line.name} · Preventive maintenance`}
        description="Tune PM intervals from real failures and keep the PFMEA current. Fixed rules recommend, with the evidence; a person accepts. Read-only toward the CMMS: accepted changes leave as a CSV."
        actions={!API_CONFIGURED ? <Badge tone="info">Sample data</Badge> : undefined} />
      <LineTabs lineId={line.id} />
      <PmLineView lineId={line.id} view={view} />
    </div>
  );
}

export default function LinePmPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LinePmInner /></Suspense>;
}
