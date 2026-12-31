"use client";
/** /company (brief 219), with the hub tabs across plants (brief 234). The roll-up maths stays the API's. */
import { Suspense } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Card, PageHeader } from "@/components/ui/primitives";
import { getHub } from "@/features/plant-hub/api";
import { TABS } from "@/features/plant-hub/logic";
import { useHubTab } from "@/features/plant-hub/tabs";
import { DepartmentsTab, GoalRows, HealthTab, LineCards, PeopleTab } from "@/features/plant-hub/views";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getCompanyOverview } from "@/features/rollup/api";
import { BiggestLosses, Excluded, OperationsCard, PlantTable, TotalTiles, WhereToHelp } from "@/features/rollup/views";
import { MayRead, NotForYou } from "@/features/access/may-read";

function Overview() {
  const { data, error } = useLoad(getCompanyOverview, []);
  return (
    <>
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
    </>
  );
}

/** The tabs that list lines, departments and people need the hub read; the overview does not. */
function HubTab({ active }: { active: string }) {
  const { data: hub, error } = useLoad(() => getHub(), []);
  if (error != null) return <ErrorNotice error={error} />;
  if (!hub) return <SkeletonRows rows={6} label="Loading" />;
  const ids = hub.plants.map((p) => p.id);
  if (active === "lines") return <LineCards hub={hub} lines={hub.lines} />;
  if (active === "departments") return <DepartmentsTab hub={hub} plantIds={ids} />;
  if (active === "goals") return <Card><GoalRows ownerIds={null} /></Card>;
  if (active === "people") return <PeopleTab me={hub.me} keep={() => true} />;
  return <HealthTab hub={hub} plantIds={ids} />;
}

function Company() {
  const { active, bar } = useHubTab(TABS, "/company");
  const tab = TABS.find((t) => t.key === active)!;
  return (
    <div className="mx-auto max-w-[1400px] space-y-4">
      <Breadcrumbs items={[{ label: "Company", href: "/company" }, ...(active === "overview" ? [] : [{ label: tab.label }])]} />
      <PageHeader title="All plants this week"
        description="One row per plant, totals over the plants whose data is trusted, the biggest losses and where help is needed." />
      {bar("Company hub")}
      {active === "overview" ? <Overview /> : <HubTab active={active} />}
    </div>
  );
}

export default function CompanyPage() {
  return (
    <MayRead read="/company/overview" otherwise={<NotForYou />} loading={<SkeletonRows rows={6} />}>
      <Suspense fallback={<SkeletonRows rows={6} />}><Company /></Suspense>
    </MayRead>
  );
}
