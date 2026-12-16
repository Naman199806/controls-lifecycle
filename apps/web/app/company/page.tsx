"use client";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { PageHeader } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getCompanyOverview } from "@/features/rollup/api";
import { BiggestLosses, Excluded, OperationsCard, PlantTable, TotalTiles, WhereToHelp } from "@/features/rollup/views";

export default function CompanyPage() {
  const { data, error } = useLoad(getCompanyOverview, []);
  return (
    <div className="mx-auto max-w-[1400px] space-y-4">
      <Breadcrumbs items={[{ label: "Plants", href: "/plants" }, { label: "Company" }]} />
      <PageHeader title="All plants this week"
        description="One row per plant, totals over the plants whose data is trusted, the biggest losses and where help is needed." />
      {error != null ? <ErrorNotice error={error} /> : !data ? <SkeletonRows rows={6} label="Loading plants" /> : (
        <>
          <TotalTiles totals={data.totals}
            counted={`${data.plants.filter((p) => p.trusted).length} of ${data.plants.length} plant(s)`} />
          <Excluded title="Left out of the company total: data not yet trusted"
            items={data.excluded_plants.map((p) => ({ id: p.plant_id, name: p.plant_name, reasons: p.reasons }))} />
          {data.truncated && <p className="text-xs text-danger">Only the first 200 lines are counted.</p>}
          <PlantTable rows={data.plants} />
          <WhereToHelp rows={data.help} />
          <BiggestLosses losses={data.losses} />
          <OperationsCard />
        </>
      )}
    </div>
  );
}
