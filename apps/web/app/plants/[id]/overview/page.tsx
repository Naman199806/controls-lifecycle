"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { ButtonLink, PageHeader } from "@/components/ui/primitives";
import { PlantTabs } from "@/features/lines/plant-tabs";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getPlantOverview } from "@/features/rollup/api";
import { BiggestLosses, Excluded, LineTable, TotalTiles, WhereToHelp } from "@/features/rollup/views";
import { MayRead, NotForYou } from "@/features/access/may-read";

function PlantOverviewInner() {
  const { id } = useParams<{ id: string }>();
  return <MayRead read={`/plants/${id}/overview`} otherwise={<NotForYou />} loading={<SkeletonRows rows={6} />}><Lines id={id} /></MayRead>;
}

function Lines({ id }: { id: string }) {
  const { data, error } = useLoad(() => getPlantOverview(id), [id]);
  return (
    <div className="mx-auto max-w-[1400px] space-y-4">
      <Breadcrumbs items={[{ label: "Plants", href: "/plants" },
        { label: data?.plant_name ?? "Plant", href: `/plants/${encodeURIComponent(id)}` }, { label: "KPIs" }]} />
      <PageHeader eyebrow={data?.plant_name} title="Every line this week"
        description="One row per line: how it ran, where the minutes went and how far the data can be trusted."
        actions={<MayRead read="/company/overview"><ButtonLink href="/company">Company view</ButtonLink></MayRead>} />
      <PlantTabs plantId={id} />
      {error != null ? <ErrorNotice error={error} /> : !data ? <SkeletonRows rows={6} label="Loading lines" /> : (
        <>
          <TotalTiles totals={data.totals} counted={`${data.totals.lines_counted} trusted line(s)`} />
          <Excluded title="Left out of the totals: data not yet trusted"
            items={data.totals.excluded.map((x) => ({ id: x.line_id, name: x.name, reasons: x.reasons }))} />
          {data.totals.no_data.length > 0 && <p className="text-xs text-ink-muted">No data this week: {data.totals.no_data.join(", ")}.</p>}
          {data.truncated && <p className="text-xs text-danger">Only the first 200 lines are shown.</p>}
          <LineTable rows={data.lines} />
          <WhereToHelp rows={data.help} />
          <BiggestLosses losses={data.losses} />
        </>
      )}
    </div>
  );
}

export default function PlantOverviewPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><PlantOverviewInner /></Suspense>;
}
