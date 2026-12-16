"use client";
/** /plant/{id}: the plant hub (brief 234). Company › plant › line › machine, and company › plant › department › person. */
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { ButtonLink, Card, PageHeader } from "@/components/ui/primitives";
import { getHub } from "@/features/plant-hub/api";
import { TABS, plantHref } from "@/features/plant-hub/logic";
import { useHubTab } from "@/features/plant-hub/tabs";
import { DepartmentsTab, GoalRows, HealthTab, LineCards, PeopleTab, PlantOverviewTab } from "@/features/plant-hub/views";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";

function PlantHub() {
  const { id } = useParams<{ id: string }>();
  const { active, bar } = useHubTab(TABS, plantHref(id));
  const { data: hub, error } = useLoad(() => getHub(id), [id]);
  if (error != null) return <ErrorNotice error={error} />;
  const name = hub?.plants.find((p) => p.id === id)?.name ?? "Plant";
  const tab = TABS.find((t) => t.key === active)!;
  return (
    <div className="mx-auto max-w-[1400px] space-y-4">
      <Breadcrumbs items={[{ label: "Company", href: "/company" }, { label: name, href: plantHref(id) },
        ...(active === "overview" ? [] : [{ label: tab.label }])]} />
      <PageHeader title={name} description="Drill into a line and its machines, or into a department and its people."
        actions={<><ButtonLink href={`/plants/${encodeURIComponent(id)}`}>Machines and storerooms</ButtonLink><ButtonLink href="/company">Company view</ButtonLink></>} />
      {bar("Plant hub")}
      {!hub ? <SkeletonRows rows={6} label="Loading plant" />
        : active === "lines" ? <LineCards hub={hub} lines={hub.lines} />
        : active === "departments" ? <DepartmentsTab hub={hub} plantIds={[id]} />
        : active === "goals" ? <Card><GoalRows ownerIds={hub.goal_owner_ids} /></Card>
        : active === "people" ? <PeopleTab me={hub.me} keep={(p) => p.plant_id === id} />
        : active === "health" ? <HealthTab hub={hub} plantIds={[id]} />
        : <PlantOverviewTab hub={hub} plantId={id} />}
    </div>
  );
}

export default function PlantHubPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><PlantHub /></Suspense>;
}
