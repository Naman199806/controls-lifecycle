"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Card, CardHeader, Field, Input, PageHeader, Select } from "@/components/ui/primitives";
import { createMachine, getLine, getPlant } from "@/features/plants/api";
import { LifecycleSourceNote } from "@/features/risk/lifecycle-source";
import { MachineTable } from "@/features/plants/machine-table";
import { NameForm } from "@/features/plants/name-form";
import { HierarchyStats } from "@/features/plants/plant-stats";
import { addCounts } from "@/features/plants/rollup";
import { loadLineMachines } from "@/features/plants/rollup-load";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";

function LinePageInner() {
  const { id } = useParams<{ id: string }>();
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    return { line, plant: await getPlant(line.plant_id) };
  }, [id]);
  const machines = useLoad(() => loadLineMachines(id), [id]);
  const [criticality, setCriticality] = useState("");
  const [downtime, setDowntime] = useState("");

  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant } = ctx.data;
  const rows = machines.data ?? [];
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[{ label: "Plants", href: "/plants" }, { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` }, { label: line.name }]} />
      <PageHeader title={line.name} eyebrow={plant.name} description="Machines on this line with their worst lifecycle status and spare coverage."
        actions={<span className="flex items-center gap-3"><Link className="text-sm font-medium underline underline-offset-2 hover:text-ink" href={`/lines/${encodeURIComponent(line.id)}/kpis`}>KPIs</Link><Link className="text-sm font-medium underline underline-offset-2 hover:text-ink" href={`/lines/${encodeURIComponent(line.id)}/proposals`}>Improvements</Link><Link className="text-sm font-medium underline underline-offset-2 hover:text-ink" href={`/lines/${encodeURIComponent(line.id)}/live`}>Live</Link><Link className="text-sm font-medium underline underline-offset-2 hover:text-ink" href={`/lines/${encodeURIComponent(line.id)}/ask`}>Ask</Link><LifecycleSourceNote /></span>} />
      <div className="space-y-6">
        {machines.data && (
          <HierarchyStats statuses={addCounts(rows.map((m) => m.statuses))} items={[
            { label: "Machines", value: rows.length },
            { label: "Devices", value: rows.reduce((n, m) => n + m.devices, 0) },
            { label: "Spares covered", value: rows.reduce((n, m) => n + m.coverage.exact, 0) },
          ]} />
        )}
        <section className="space-y-2">
          <h2 className="text-sm font-semibold text-ink">Machines</h2>
          {machines.error != null ? <ErrorNotice error={machines.error} /> : !machines.data ? <SkeletonRows label="Loading machines" /> : (
            <MachineTable rows={rows} lineName={() => line.name} empty={{
              title: "No machines on this line yet",
              body: "Add one below, then upload its PLC project to list its devices.",
            }} />
          )}
        </section>
        <Card>
          <CardHeader title="Add machine" subtitle="Criticality and downtime cost feed the risk score." />
          <div className="px-4 py-3">
            <NameForm label="Add machine" placeholder="Filler FL-200" onSubmit={async (name) => {
              await createMachine(id, { name, criticality: criticality ? Number(criticality) : null, downtime_cost_per_hour: downtime ? Number(downtime) : null });
              setDowntime(""); setCriticality(""); machines.reload();
            }}>
              <div className="w-44">
                <Field label="Criticality">
                  <Select className="h-10" value={criticality} onChange={(e) => setCriticality(e.target.value)}>
                    <option value="">—</option>
                    {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}{n === 5 ? " (line stops)" : n === 1 ? " (low)" : ""}</option>)}
                  </Select>
                </Field>
              </div>
              <div className="w-40">
                <Field label="Downtime $/h (optional)">
                  <Input className="h-10 tabular-nums" type="number" min={0} step={50} value={downtime} onChange={(e) => setDowntime(e.target.value)} />
                </Field>
              </div>
            </NameForm>
          </div>
        </Card>
      </div>
    </div>
  );
}

export default function LinePage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LinePageInner /></Suspense>;
}
