"use client";
/** Machine › Parts and documents › Parts and spares (briefs 103, 143): the machine's parts with spare count, bin and
 *  lifecycle status. No spare first. */
import { Suspense, useMemo } from "react";
import { DataTable, type Column } from "@/components/ui/data-table";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Answer } from "@/components/ui/page-parts";
import { Badge, ButtonLink, EmptyState, StatusPill } from "@/components/ui/primitives";
import { lifecycleOf } from "@/features/risk/lifecycle";
import { DEMO_LIFECYCLE } from "@/features/risk/lifecycle-source";
import { PartChip } from "@/components/parts/part-chip";
import { MachinePage } from "@/features/machines/machine-page";
import { listMachineDevices, machineCoverage } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";

const SPARE: Record<string, { label: string; tone: "success" | "info" | "danger" }> = {
  exact: { label: "On the shelf", tone: "success" },
  series_mismatch: { label: "Series mismatch", tone: "info" },
  no_spare: { label: "No spare", tone: "danger" },
};

type PartRow = Awaited<ReturnType<typeof listMachineDevices>>[number];

function PartRows({ machineId }: { machineId: string }) {
  const { data, error } = useLoad(async () => {
    const [devices, matches] = await Promise.all([listMachineDevices(machineId), machineCoverage(machineId)]);
    return { devices, byCat: new Map(matches.map((m) => [m.catalog_number, m])) };
  }, [machineId]);
  const byCat = data?.byCat;
  const columns = useMemo<Column<PartRow>[]>(() => {
    const spare = (d: PartRow) => (byCat?.get(d.device.catalog_number)?.match_type ?? "");
    return [
      { id: "catalog", header: "Catalog no.", value: (d) => d.device.catalog_number, pinned: true, phone: 1, cell: (d) => <PartChip catalog={d.device.catalog_number} href={`/devices/${encodeURIComponent(d.id)}`} />, card: (d) => d.device.catalog_number },
      { id: "part", header: "Part", value: (d) => d.device.name, searchText: (d) => d.device.vendor ?? "", cell: (d) => <>{d.device.name}<span className="block text-xs text-ink-muted">{d.device.vendor}</span></> },
      { id: "lifecycle", header: "Lifecycle", value: (d) => lifecycleOf(d.device.catalog_number, DEMO_LIFECYCLE).status, filter: "select", cell: (d) => <StatusPill status={lifecycleOf(d.device.catalog_number, DEMO_LIFECYCLE).status} />, card: (d) => lifecycleOf(d.device.catalog_number, DEMO_LIFECYCLE).status },
      { id: "spare", header: "Spare", phone: 2, value: (d) => (SPARE[spare(d)]?.label ?? "Not checked"), filter: "select", sortValue: (d) => ({ no_spare: 0, series_mismatch: 1, exact: 2 } as Record<string, number>)[spare(d)] ?? 3,
        cell: (d) => { const s = SPARE[spare(d)]; return s ? <Badge tone={s.tone}>{s.label}</Badge> : <span className="text-ink-faint">Not checked</span>; }, card: (d) => SPARE[spare(d)]?.label ?? "Not checked" },
      { id: "qty", header: "On hand", numeric: true, phone: 3, value: (d) => byCat?.get(d.device.catalog_number)?.qty_available ?? null },
      { id: "bin", header: "Bin", value: (d) => byCat?.get(d.device.catalog_number)?.bins.join(", ") ?? "", className: "font-mono text-xs" },
    ];
  }, [byCat]);
  if (error != null) return <ErrorNotice error={error} />;
  if (!data) return <SkeletonRows rows={5} label="Loading parts" />;
  if (!data.devices.length) {
    return <EmptyState title="No parts listed for this machine yet" body="Upload its PLC project or import your asset register to list its devices."
      action={<ButtonLink href="/add-data" variant="primary">Add data</ButtonLink>} />;
  }
  const order = { no_spare: 0, series_mismatch: 1, exact: 2 } as Record<string, number>;
  const rows = [...data.devices].sort((a, b) =>
    (order[data.byCat.get(a.device.catalog_number)?.match_type ?? ""] ?? 3) - (order[data.byCat.get(b.device.catalog_number)?.match_type ?? ""] ?? 3));
  const noSpare = rows.filter((d) => data.byCat.get(d.device.catalog_number)?.match_type === "no_spare").length;
  return (
    <>
    <Answer tone={noSpare ? "bad" : "good"}>
      {noSpare ? `${noSpare} of ${rows.length} parts have no spare on the shelf.` : `Every one of the ${rows.length} parts has a spare on the shelf or a close match.`}
    </Answer>
    <DataTable<PartRow> tableId="machine-parts" label="Parts of this machine" noun={{ one: "part", many: "parts" }}
      columns={columns} rows={rows} rowId={(d) => d.id} defaultSort={{ id: "spare", dir: "asc" }} />
    </>
  );
}

export default function MachinePartsPage() {
  return (
    <Suspense fallback={<SkeletonRows rows={5} />}>
      <MachinePage title="Which parts could stop this machine?" description="Every part on this machine, its lifecycle, and whether a spare is on the shelf and in which bin. No spare first."
        action={(m) => <ButtonLink href={`/sourcing/new?machine=${encodeURIComponent(m.id)}`} variant="primary">Get quotes</ButtonLink>}>
        {({ machine }) => <PartRows machineId={machine.id} />}
      </MachinePage>
    </Suspense>
  );
}
