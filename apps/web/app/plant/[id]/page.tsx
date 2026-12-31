"use client";
/** /plant/{id}: the plant hub (brief 234). Company › plant › line › machine, and company › plant › department › person. */
import dynamic from "next/dynamic";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { ButtonLink, Card, PageHeader } from "@/components/ui/primitives";
import { getHub } from "@/features/plant-hub/api";
import { TABS, plantHref } from "@/features/plant-hub/logic";
import { useHubTab } from "@/features/plant-hub/tabs";
import { PageSkeleton } from "@/components/ui/skeleton";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { MayRead, useMayRead } from "@/features/access/may-read";

// Brief 245: only the tab on screen is loaded. Goals, departments, people and health come on demand.
const tabLoading = () => <PageSkeleton shape="cards" label="Loading" />;
const LineCards = dynamic(() => import("@/features/plant-hub/views").then((m) => m.LineCards), { loading: tabLoading });
const PlantOverviewTab = dynamic(() => import("@/features/plant-hub/views").then((m) => m.PlantOverviewTab), { loading: tabLoading });
const DepartmentsTab = dynamic(() => import("@/features/plant-hub/views").then((m) => m.DepartmentsTab), { loading: tabLoading });
const PeopleTab = dynamic(() => import("@/features/plant-hub/views").then((m) => m.PeopleTab), { loading: tabLoading });
const HealthTab = dynamic(() => import("@/features/plant-hub/views").then((m) => m.HealthTab), { loading: tabLoading });
const GoalRows = dynamic(() => import("@/features/plant-hub/views").then((m) => m.GoalRows), { loading: tabLoading });

function PlantHub() {
  const { id } = useParams<{ id: string }>();
  // Brief 392: an Overview the server refuses this person is not among the tabs, so "Plant" opens on its lines.
  const refused = useMayRead(`/plants/${id}/overview`) === false;
  const { active, bar } = useHubTab(refused ? TABS.filter((t) => t.key !== "overview") : TABS, plantHref(id));
  const { data: hub, error } = useLoad(() => getHub(id), [id]);
  if (error != null) return <ErrorNotice error={error} />;
  const name = hub?.plants.find((p) => p.id === id)?.name ?? "Plant";
  const tab = TABS.find((t) => t.key === active)!;
  return (
    <div className="mx-auto max-w-[1400px] space-y-4">
      <Breadcrumbs items={[{ label: "Company", href: "/company" }, { label: name, href: plantHref(id) },
        ...(active === "overview" ? [] : [{ label: tab.label }])]} />
      <PageHeader title={name} description="Drill into a line and its machines, or into a department and its people."
        actions={<><ButtonLink href={`/plants/${encodeURIComponent(id)}`}>Machines and storerooms</ButtonLink><MayRead read="/company/overview"><ButtonLink href="/company">Company view</ButtonLink></MayRead></>} />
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
