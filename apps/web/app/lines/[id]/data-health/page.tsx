"use client";
/** Data health (brief 214): is this line's data telling the truth? Signals with problems, since when, and where to fix. */
import { useParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { PageQuestion } from "@/components/ui/page-parts";
import { Badge, Select } from "@/components/ui/primitives";
import { getLine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { LineTabs } from "@/features/lines/line-tabs";
import { getDataQuality } from "@/features/data-quality/api";
import { DataHealthView } from "@/features/data-quality/health-view";
import { ClockNote } from "@/features/source-clock/lazy";
import { API_CONFIGURED } from "@/lib/api";

function DataHealthInner() {
  const { id } = useParams<{ id: string }>();
  const [hours, setHours] = useState(24);
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    return { line, plant: await getPlant(line.plant_id) };
  }, [id]);
  const lineName = ctx.data?.line.name ?? "";
  const health = useLoad(() => (lineName ? getDataQuality(id, lineName, hours) : Promise.resolve(null)), [id, lineName, hours]);

  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant } = ctx.data;
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` },
        { label: line.name, href: `/lines/${encodeURIComponent(line.id)}` },
        { label: "Data health" },
      ]} />
      <PageQuestion context={<>{plant.name} · {line.name}</>} question="Can I trust this line's numbers?"
        note="Frozen tags, gaps, counter resets and impossible values are caught here before anyone reads a KPI."
        action={
          <div className="flex items-center gap-2">
            {!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}
            <label className="sr-only" htmlFor="dq-hours">Period</label>
            <Select id="dq-hours" className="h-10 w-36" value={hours} onChange={(e) => setHours(Number(e.target.value))}>
              <option value={8}>Last 8 hours</option>
              <option value={24}>Last 24 hours</option>
              <option value={72}>Last 3 days</option>
              <option value={168}>Last 7 days</option>
            </Select>
          </div>
        } />
      <LineTabs lineId={line.id} />
      <ClockNote lineId={line.id} />
      {health.error != null ? <ErrorNotice error={health.error} />
        : !health.data ? <SkeletonRows rows={6} label="Checking the data" />
        : <DataHealthView data={health.data} />}
    </div>
  );
}

export default function LineDataHealthPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><DataHealthInner /></Suspense>;
}
