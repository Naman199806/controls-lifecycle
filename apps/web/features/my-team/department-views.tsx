"use client";
/** Department pages (brief 226): one department, and plant leadership's view of all departments of a plant. */
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Card, CardHeader, PageHeader, Select, Stat, Table, Td, Th } from "@/components/ui/primitives";
import { PageSkeleton } from "@/components/ui/skeleton";
import { NextStep } from "@/features/empty-states";
import { useLoad } from "@/features/plants/use-load";
import { useHealth } from "@/features/project-health/api";
import { HealthBadge } from "@/features/project-health/badge";
import { getDepartment, getPlantView, TEAM_USES_API } from "./api";
import { DepartmentCards, Goals, Health, projectHref } from "./bits";
import { dateText } from "./logic";
import { PeopleTable } from "./people-table";
import { MayRead, NotForYou } from "@/features/access/may-read";

const sample = !TEAM_USES_API ? <Badge tone="info">Sample data</Badge> : undefined;

export function PlantDepartmentsView() {
  const [plant, setPlant] = useState<string | undefined>(undefined);
  const { data, error } = useLoad(() => getPlantView(plant), [plant ?? ""]);
  return (
    <div className="mx-auto max-w-[1400px] space-y-4">
      <PageHeader eyebrow={data?.plant_name} title="Departments" description="All departments of one plant side by side: goals and KPI status. Open one for its people and work."
        actions={sample} />
      {data && data.plants.length > 1 && (
        <label className="flex items-center gap-2 text-sm text-ink">Plant
          <Select aria-label="Plant" value={data.plant_id} className="w-auto" onChange={(e) => setPlant(e.target.value)}>
            {data.plants.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </Select>
        </label>
      )}
      {error != null ? <ErrorNotice error={error} /> : !data ? <PageSkeleton shape="cards" label="Loading departments" />
        : data.departments.length === 0 ? <NextStep step="importOrg" title="No departments here yet" why="Departments show once people are placed in the org chart." />
          : <DepartmentCards departments={data.departments} plant={data.plant_id} />}
    </div>
  );
}

export function DepartmentView({ departmentId }: { departmentId: string }) {
  return <MayRead read={`/my-team/departments/${departmentId}`} otherwise={<NotForYou />} loading={<PageSkeleton shape="tiles" label="Loading department" heading />}><OneDepartment departmentId={departmentId} /></MayRead>;
}

function OneDepartment({ departmentId }: { departmentId: string }) {
  const plant = useSearchParams().get("plant") ?? undefined;
  const { data, error } = useLoad(() => getDepartment(departmentId, plant), [departmentId, plant ?? ""]);
  const facts = useHealth((data?.projects ?? []).map((p) => p.id));
  if (error != null) return <ErrorNotice error={error} />;
  if (!data) return <PageSkeleton shape="tiles" label="Loading department" heading />;
  return (
    <div className="mx-auto max-w-[1400px] space-y-4">
      <Breadcrumbs items={[{ label: "Departments", href: "/departments" }, { label: data.name }]} />
      <PageHeader title={data.name} description={`${data.people_count} people.`} actions={sample} />
      <div className="grid gap-3 sm:grid-cols-4">
        <Card className="px-4 py-3"><div className="text-xs font-medium text-ink-muted">People&apos;s goals</div><div className="mt-2 text-sm"><Goals counts={data.goals} /></div></Card>
        <Stat label="Open tickets" value={data.open_work.open} />
        <Stat label="Overdue" value={data.open_work.overdue} tone={data.open_work.overdue ? "danger" : undefined} />
        <Stat label="Waiting" value={data.open_work.waiting} />
      </div>
      <Card data-testid="department-goals">
        <CardHeader title="Department goals" />
        {data.department_goals.length === 0 ? <div className="p-4"><NextStep step="setGoal" title="No department goals yet" why="A goal shows whether the work of this department is moving its numbers." /></div> : (
          <ul className="divide-y divide-line">{data.department_goals.map((g) => (
            <li key={g.id} className="flex flex-wrap items-center gap-2 px-4 py-2 text-sm">
              <span className="font-medium text-ink">{g.title}</span><Health health={g.status === "proposed" ? null : g.status} /><span className="text-ink-muted">due {dateText(g.due)}</span>
            </li>
          ))}</ul>
        )}
      </Card>
      <Card data-testid="department-kpis">
        <CardHeader title="KPIs" subtitle="Counted per line, machine or team that owns them. Never averaged." />
        {data.kpis.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">No data yet.</p> : (
          <Table aria-label="Department KPIs">
            <thead><tr><Th>KPI</Th><Th>Owners</Th><Th>Worse 3 weeks running</Th><Th>No data yet</Th></tr></thead>
            <tbody>{data.kpis.map((k) => <tr key={k.key}><Td>{k.name}{k.unit ? ` (${k.unit})` : ""}</Td><Td>{k.owners}</Td><Td>{k.worsening}</Td><Td>{k.no_data}</Td></tr>)}</tbody>
          </Table>
        )}
      </Card>
      <section aria-label="People" data-testid="department-people" className="space-y-2">
        <h2 className="text-sm font-semibold text-ink">People{data.whole ? "" : " under you"}</h2>
        {data.people.length ? <PeopleTable rows={data.people} expandable={false} /> : <p className="text-sm text-ink-muted">Nobody here reports to you.</p>}
      </section>
      <Card data-testid="department-projects">
        <CardHeader title="Projects" />
        {data.projects.length === 0 ? <div className="p-4"><NextStep step="startTemplate" title="No projects yet" why="A project keeps the work, its owner and its result in one place." /></div> : (
          <ul className="divide-y divide-line">{data.projects.map((p) => (
            <li key={p.id} className="flex flex-wrap items-center gap-2 px-4 py-2 text-sm">
              <Link className="font-medium underline" href={projectHref(p.id)}>{p.title}</Link>
              <span className="text-ink-muted">{p.owner_name} · {p.line_name}</span>{facts[p.id] ? <HealthBadge value={facts[p.id]} /> : <Health health={p.health} />}
            </li>
          ))}</ul>
        )}
      </Card>
    </div>
  );
}
