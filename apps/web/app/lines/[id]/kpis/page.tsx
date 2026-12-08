"use client";
import { useParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, PageHeader, Select } from "@/components/ui/primitives";
import { getLine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { LineTabs } from "@/features/lines/line-tabs";
import { useMachineRedirect } from "@/features/lines/machine-redirect";
import { getLineKpis } from "@/features/kpis/api";
import { MesImportCard } from "@/features/kpis/import-card";
import { LineKpiView } from "@/features/kpis/kpi-view";
import { API_CONFIGURED } from "@/lib/api";

function LineKpisInner() {
  const { id } = useParams<{ id: string }>();
  const [days, setDays] = useState(7);
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    return { line, plant: await getPlant(line.plant_id) };
  }, [id]);
  const lineName = ctx.data?.line.name ?? "";
  const kpis = useLoad(() => (lineName ? getLineKpis(id, lineName, days) : Promise.resolve(null)), [id, lineName, days]);
  // One machine's KPIs moved to Machine › Performance (brief 104).
  if (useMachineRedirect("performance")) return <SkeletonRows rows={6} label="Opening the machine's performance" />;

  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant } = ctx.data;
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` },
        { label: line.name, href: `/lines/${encodeURIComponent(line.id)}` },
        { label: "KPIs" },
      ]} />
      <PageHeader eyebrow={line.name} title="KPIs & losses"
        description="OEE, top losses and machine reliability from your MES exports. Imported read-only; nothing is written back."
        actions={
          <div className="flex items-center gap-2">
            {!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}
            <label className="sr-only" htmlFor="kpi-days">Period</label>
            <Select id="kpi-days" className="h-10 w-36" value={days} onChange={(e) => setDays(Number(e.target.value))}>
              <option value={7}>Last 7 days</option>
              <option value={30}>Last 30 days</option>
              <option value={90}>Last 90 days</option>
            </Select>
          </div>
        } />
      <LineTabs lineId={line.id} />
      <div className="space-y-6">
        {kpis.error != null ? <ErrorNotice error={kpis.error} />
          : !kpis.data ? <SkeletonRows rows={6} label="Loading KPIs" />
          : <LineKpiView data={kpis.data} />}
        <MesImportCard onImported={kpis.reload} />
      </div>
    </div>
  );
}

export default function LineKpisPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LineKpisInner /></Suspense>;
}
