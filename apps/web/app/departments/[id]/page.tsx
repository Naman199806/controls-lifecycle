"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { useMayRead } from "@/features/access/may-read";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Card, EmptyState, PageHeader } from "@/components/ui/primitives";
import { DepartmentQueue } from "@/features/department-work/department-queue";
import { isDepartment } from "@/features/department-work/logic";
import { DepartmentView } from "@/features/my-team/department-views";
import { getOrg } from "@/features/org/api";
import { getHub } from "@/features/plant-hub/api";
import { DEPARTMENT_TABS, departmentHref, findDepartment, linesOf, plantHref } from "@/features/plant-hub/logic";
import { useHubTab } from "@/features/plant-hub/tabs";
import { GoalRows, LineCards, PeopleTab } from "@/features/plant-hub/views";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";

/** The tabs brief 234 adds: the department's lines, queue (227), goals and people. <id> is its id or its key. */
function HubTab({ id, active, plantId }: { id: string; active: string; plantId: string | null }) {
  const { data: hub, error } = useLoad(() => getHub(plantId ?? undefined), [plantId ?? ""]);
  const org = useLoad(getOrg, []);
  if (error != null) return <ErrorNotice error={error} />;
  if (!hub) return <SkeletonRows rows={6} label="Loading department" />;
  const department = findDepartment(hub.departments, id);
  if (!department) return <EmptyState title="Department not found" body="Pick one from the plant's Departments tab." />;
  const plant = plantId ?? hub.current_plant_id;
  const tab = DEPARTMENT_TABS.find((t) => t.key === active)!;
  const members = (org.data?.positions ?? []).filter((p) => p.department_id === department.id && p.user_id).map((p) => p.user_id as string);
  return (
    <>
      <Breadcrumbs items={[{ label: "Company", href: "/company" },
        ...(plant ? [{ label: hub.plants.find((p) => p.id === plant)?.name ?? "Plant", href: plantHref(plant, "departments") }] : []),
        { label: department.name, href: departmentHref(department.id, "overview", plantId ?? undefined) }, { label: tab.label }]} />
      <PageHeader title={department.name} description={tab.label} />
      {active === "lines" ? <LineCards hub={hub} lines={linesOf(hub.lines, department)} />
        : active === "queue" ? (isDepartment(department.key) ? <DepartmentQueue key={department.key} department={department.key} /> : null)
        : active === "goals" ? <Card><GoalRows ownerIds={[department.id, ...members]} /></Card>
        : <PeopleTab me={hub.me} keep={(p) => p.department_id === department.id && (!plantId || p.plant_id === plantId)} />}
    </>
  );
}

/** /departments/<id>: one department (brief 226), as the first tab. */
function Department() {
  const { id } = useParams<{ id: string }>();
  // Brief 392: an Overview the server refuses this person is not among the tabs, so "My department" opens on the rest.
  const refused = useMayRead(`/my-team/departments/${id}`) === false;
  const tabs = refused ? DEPARTMENT_TABS.filter((t) => t.key !== "overview") : DEPARTMENT_TABS;
  const { active, bar, plant } = useHubTab(tabs, `/departments/${encodeURIComponent(id)}`);
  return (
    <div className="mx-auto max-w-[1400px] space-y-4">
      {bar("Department")}
      {active === "overview" ? <DepartmentView departmentId={id} /> : <HubTab id={id} active={active} plantId={plant} />}
    </div>
  );
}

export default function DepartmentPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Department /></Suspense>;
}
