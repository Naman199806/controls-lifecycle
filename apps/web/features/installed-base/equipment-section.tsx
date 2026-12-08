"use client";
import Link from "next/link";
import { CatalogNo, EmptyState, StatusPill, Table, Td, Th } from "@/components/ui/primitives";
import { ErrorNotice } from "@/components/ui/error-notice";
import { CategoryLabel } from "@/features/plants/category-icon";
import { listLines, listMachines, listPlants } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import type { EquipmentEntry, EquipmentRow } from "./plant-equipment";

/** Every machine in every plant the user can see, with its line and plant names. */
export async function loadPlantEquipment(): Promise<EquipmentEntry[]> {
  const plants = await listPlants();
  const perPlant = await Promise.all(plants.map(async (plant) => {
    const lines = await listLines(plant.id);
    const perLine = await Promise.all(lines.map(async (line) =>
      (await listMachines(line.id)).map((machine) => ({ machine, line: line.name, plant: plant.name }))));
    return perLine.flat();
  }));
  return perPlant.flat();
}

const href = (id: string) => `/machines/${encodeURIComponent(id)}`;

function ModelCell({ r }: { r: EquipmentRow }) {
  if (!r.model) return <span className="text-ink-faint">—</span>;
  return (
    <span className="flex flex-col">
      <span className="whitespace-nowrap"><CatalogNo>{r.model}</CatalogNo></span>
      {r.manufacturer && <span className="text-xs text-ink-muted">{r.manufacturer}</span>}
    </span>
  );
}

/** Compressors, robots, CNC, tools, instruments...: whole machines, worst lifecycle status first. */
export function EquipmentSection({ rows, total, loading, error }: {
  rows: EquipmentRow[]; total: number; loading: boolean; error: unknown;
}) {
  return (
    <section aria-labelledby="equipment-h" className="rounded-lg border border-line bg-surface shadow-card">
      <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 rounded-t-lg border-b border-line bg-surface-sunken px-4 py-2">
        <h2 id="equipment-h" className="text-sm font-semibold text-ink">Plant equipment</h2>
        <span className="text-xs text-ink-muted">Whole machines tracked as catalog parts · worst status first</span>
        {!loading && error == null && <span className="ml-auto text-xs tabular-nums text-ink-muted">{rows.length} of {total}</span>}
      </div>
      <div className="p-3">
        {error != null ? <ErrorNotice error={error} /> : loading ? <SkeletonRows rows={4} label="Loading plant equipment" /> : total === 0 ? (
          <EmptyState title="No plant equipment yet"
            body="Compressors, robots, CNC machines, tools and instruments appear here once a machine on a line has a category." />
        ) : rows.length === 0 ? (
          <p className="px-1 py-2 text-sm text-ink-muted">No equipment matches the filter.</p>
        ) : (
          <>
            <div className="hidden md:block">
              <Table>
                <thead>
                  <tr><Th>Status</Th><Th>Machine</Th><Th>Category</Th><Th>Model</Th><Th>Line</Th><Th className="text-right">Criticality</Th></tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.id} className="hover:bg-surface-sunken">
                      <Td><StatusPill status={r.status} /></Td>
                      <Td>
                        <Link href={href(r.id)} className="font-medium text-ink hover:text-accent-strong hover:underline">{r.name}</Link>
                      </Td>
                      <Td><CategoryLabel category={r.category} className="text-ink" /></Td>
                      <Td><ModelCell r={r} /></Td>
                      <Td><div className="text-ink">{r.line}</div><div className="text-xs text-ink-muted">{r.plant}</div></Td>
                      <Td className="text-right tabular-nums">{r.criticality ?? "—"}</Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            </div>
            <ul className="space-y-2 md:hidden">
              {rows.map((r) => (
                <li key={r.id}>
                  <Link href={href(r.id)} className="block min-h-10 rounded-lg border border-line bg-surface px-4 py-3">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="truncate font-medium text-ink">{r.name}</div>
                        <CategoryLabel category={r.category} className="mt-0.5" />
                      </div>
                      <StatusPill status={r.status} />
                    </div>
                    <div className="mt-2 flex items-end justify-between gap-2 text-xs">
                      <ModelCell r={r} />
                      <span className="text-right text-ink-muted">{r.line}{r.criticality != null ? ` · Criticality ${r.criticality}` : ""}</span>
                    </div>
                  </Link>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    </section>
  );
}
