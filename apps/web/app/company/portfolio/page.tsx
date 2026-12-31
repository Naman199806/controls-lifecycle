"use client";
/** /company/portfolio (brief 301): every plant and line side by side, like for like. For operations, admins and plant managers. */
import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { PageHeader } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getPortfolio } from "@/features/portfolio/api";
import { parseFilters, visibleLines, visiblePlants } from "@/features/portfolio/logic";
import { Explainer, ExportBar, FilterBar, LineTable, PlantTable } from "@/features/portfolio/views";
import { MayRead, NotForYou } from "@/features/access/may-read";

function Portfolio() {
  const filters = parseFilters(useSearchParams());
  const { data, error } = useLoad(() => getPortfolio(filters), [filters.weeks, filters.plant]);
  return (
    <div className="mx-auto max-w-7xl space-y-4">
      <Breadcrumbs items={[{ label: "Company", href: "/company" }, { label: "Every plant at a glance" }]} />
      <PageHeader title="Every plant at a glance"
        description="Plants and lines side by side: OEE, top loss, open critical work, data freshness and the trend. Lines and plants, never people."
        actions={<ExportBar filters={filters} />} />
      {error != null ? <ErrorNotice error={error} /> : !data ? <SkeletonRows rows={6} label="Loading plants" /> : (
        <>
          <FilterBar data={data} filters={filters} />
          <Explainer data={data} />
          <h2 className="text-sm font-semibold text-ink">Plants</h2>
          <PlantTable rows={visiblePlants(data, filters)} filters={filters} />
          <h2 className="text-sm font-semibold text-ink">{filters.plant ? "Lines of this plant" : "Lines"}</h2>
          <LineTable rows={visibleLines(data, filters)} filters={filters} />
        </>
      )}
    </div>
  );
}

export default function PortfolioPage() {
  return <MayRead read="/portfolio" otherwise={<NotForYou />}><Suspense fallback={<SkeletonRows rows={6} />}><Portfolio /></Suspense></MayRead>;
}
