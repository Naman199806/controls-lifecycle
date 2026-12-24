"use client";
import { Suspense } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { ButtonLink, Card, CardHeader, EmptyState, PageHeader } from "@/components/ui/primitives";
import { createStoreroom, getPlant, listStorerooms } from "@/features/plants/api";
import { LifecycleSourceNote } from "@/features/risk/lifecycle-source";
import { MachineTable } from "@/features/plants/machine-table";
import { NameForm } from "@/features/plants/name-form";
import { HierarchyStats } from "@/features/plants/plant-stats";
import { addCounts } from "@/features/plants/rollup";
import { loadPlantLines } from "@/features/plants/rollup-load";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { ExportReportButton } from "@/features/reports/export-report-button";
import { PlantTabs } from "@/features/lines/plant-tabs";
import { Needs } from "@/features/write-access/needs";

function PlantPageInner() {
  const { id } = useParams<{ id: string }>();
  const plant = useLoad(() => getPlant(id), [id]);
  const lines = useLoad(() => loadPlantLines(id), [id]);
  const rooms = useLoad(() => listStorerooms(id), [id]);
  if (plant.error != null) return <ErrorNotice error={plant.error} />;
  if (!plant.data) return <SkeletonRows rows={6} label="Loading plant" />;
  const p = plant.data;
  const machines = lines.data?.flatMap((l) => l.machines) ?? [];
  const lineNames = new Map((lines.data ?? []).map((l) => [l.line.id, l.line.name]));
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[{ label: "Plants", href: "/plants" }, { label: p.name }]} />
      <PageHeader title={p.name} eyebrow={p.site_code ? <span className="font-mono">{p.site_code}</span> : undefined}
        description="Lines, machines and spare coverage for this plant." actions={<><LifecycleSourceNote /><ExportReportButton scope="plant" id={p.id} plantId={p.id} /></>} />
      <PlantTabs plantId={p.id} />
      <div className="space-y-6">
        {lines.data && (
          <HierarchyStats statuses={addCounts(machines.map((m) => m.statuses))} items={[
            { label: "Lines", value: lines.data.length },
            { label: "Machines", value: machines.length },
            { label: "Devices", value: machines.reduce((n, m) => n + m.devices, 0) },
          ]} />
        )}

        <section className="space-y-2">
          <h2 className="text-sm font-semibold text-ink">Machines</h2>
          {lines.error != null ? <ErrorNotice error={lines.error} /> : !lines.data ? <SkeletonRows label="Loading machines" /> : (
            <MachineTable rows={machines} lineName={(lid) => lineNames.get(lid)} empty={{
              title: "No machines yet",
              body: lines.data.length === 0 ? "Add a production line below, then add the machines on it." : "Open a line below and add its machines.",
            }} />
          )}
        </section>

        <div className="grid items-start gap-4 lg:grid-cols-2">
          <Card>
            <CardHeader title="Lines" subtitle="Production lines in this plant. Adding one takes five short steps." />
            <div className="space-y-3 px-4 py-3">
              {lines.error != null ? <ErrorNotice error={lines.error} /> : !lines.data ? <SkeletonRows rows={2} /> : lines.data.length === 0 ? (
                <EmptyState title="No lines yet" body="Add a production line, then add the machines on it." />
              ) : (
                <ul className="divide-y divide-line rounded-md border border-line">
                  {lines.data.map((l) => (
                    <li key={l.line.id}>
                      <Link className="flex min-h-10 items-center justify-between px-3 py-2 hover:bg-surface-sunken" href={`/lines/${encodeURIComponent(l.line.id)}`}>
                        <span className="font-medium text-ink">{l.line.name}</span>
                        <span className="text-xs tabular-nums text-ink-muted">{l.machines.length} {l.machines.length === 1 ? "machine" : "machines"}</span>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
              <ButtonLink href={`/lines/new?plant=${encodeURIComponent(id)}`} variant="primary" className="min-h-11 md:min-h-0">Add line</ButtonLink>
            </div>
          </Card>
          <Card>
            <CardHeader title="Storerooms" subtitle="Where spares are counted for machine coverage."
              actions={<ButtonLink href="/installed-base" size="sm">Import stock</ButtonLink>} />
            <div className="space-y-3 px-4 py-3">
              {rooms.error != null ? <ErrorNotice error={rooms.error} /> : !rooms.data ? <SkeletonRows rows={2} /> : rooms.data.length === 0 ? (
                <EmptyState title="No storerooms yet" body="Add one so machine coverage can count your spares." />
              ) : (
                <ul className="divide-y divide-line rounded-md border border-line">
                  {rooms.data.map((r) => <li key={r.id} className="flex min-h-10 items-center px-3 py-2 text-ink">{r.name}</li>)}
                </ul>
              )}
              <Needs action="plant_settings.spares" block><NameForm label="Add storeroom" placeholder="Main crib" onSubmit={async (name) => { await createStoreroom(id, { name }); rooms.reload(); }} /></Needs>
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}

export default function PlantPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><PlantPageInner /></Suspense>;
}
