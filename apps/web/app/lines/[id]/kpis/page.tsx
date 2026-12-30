"use client";
import dynamic from "next/dynamic";
import { useParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { PageQuestion } from "@/components/ui/page-parts";
import { Badge, Select } from "@/components/ui/primitives";
import { getLine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { PageSkeleton } from "@/components/ui/skeleton";
import { useLoad } from "@/features/plants/use-load";
import { ClockNote } from "@/features/source-clock/lazy";
import { LineTabs } from "@/features/lines/line-tabs";
import { useMachineRedirect } from "@/features/lines/machine-redirect";
import { getLineKpis } from "@/features/kpis/api";
import { AreaFilter } from "@/features/line-areas/area-filter";
import { useLineArea } from "@/features/line-areas/use-line-area";
import { useT } from "@/lib/i18n/use-locale";
import { LineKpiView } from "@/features/kpis/kpi-view";
import { getDataQuality } from "@/features/data-quality/api";
import { windowHours } from "@/features/data-quality/logic";
import { API_CONFIGURED } from "@/lib/api";

// only while a line catches up after an outage
const CatchUpNote = dynamic(() => import("@/features/catch-up/catch-up-note").then((m) => m.CatchUpNote), { loading: () => null });
// only lines split into areas have it; each with its own fallback, or the page blanks while it loads
const AreaNumbers = dynamic(() => import("@/features/line-areas/area-numbers").then((m) => m.AreaNumbers), { loading: () => null });
// below the answer, so it loads after it
const MesImportCard = dynamic(() => import("@/features/kpis/import-card").then((m) => m.MesImportCard), { loading: () => <SkeletonRows rows={2} /> });

function LineKpisInner() {
  const { id } = useParams<{ id: string }>();
  const [days, setDays] = useState(7);
  const areas = useLineArea(id);
  const { t } = useT();
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    return { line, plant: await getPlant(line.plant_id) };
  }, [id]);
  const lineName = ctx.data?.line.name ?? "";
  const kpis = useLoad(() => (lineName ? getLineKpis(id, lineName, days) : Promise.resolve(null)), [id, lineName, days]);
  // Brief 214: a trust label per KPI. A failed check never blocks the KPIs: the badge is simply absent.
  const trust = useLoad(() => (lineName ? getDataQuality(id, lineName, windowHours(days)).catch(() => null) : Promise.resolve(null)), [id, lineName, days]);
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
      <PageQuestion context={<>{plant.name} · {line.name}</>} question={`Where does ${line.name} lose time?`}
        action={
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
      {/* Brief 143: the import card is not the answer; it sits below the details. */}
      <LineTabs lineId={line.id} />
      <CatchUpNote lineId={line.id} />
      <ClockNote lineId={line.id} />
      <AreaFilter state={areas} />
      <div className="space-y-6">
        {areas.data.offered && <AreaNumbers lineId={line.id} days={days} scope={areas.scope} />}
        {areas.scope && <p className="text-sm font-semibold text-ink-muted">{t("area.whole_caption")}</p>}
        {kpis.error != null ? <ErrorNotice error={kpis.error} />
          : !kpis.data ? <PageSkeleton shape="tiles" label="Loading KPIs" />
          : <LineKpiView data={kpis.data} trust={trust.data} lineId={line.id} />}
        <MesImportCard onImported={kpis.reload} />
      </div>
    </div>
  );
}

export default function LineKpisPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LineKpisInner /></Suspense>;
}
