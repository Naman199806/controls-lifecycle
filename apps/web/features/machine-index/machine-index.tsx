"use client";
/** Machines and HMI screens index (brief 167; table by brief 181): the shared DataTable over the machines the caller
 *  can see, with line and plant filters, sorting, CSV export and a card per machine on a phone. Read-only. */
import { useMemo } from "react";
import { DataTable, type Column } from "@/components/ui/data-table";
import { ButtonLink, EmptyState, PageHeader } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { loadAllMachines } from "./load";
import { COPY, machineHref, type IndexKind, type IndexMachine } from "./logic";

export function MachineIndex({ kind }: { kind: IndexKind }) {
  const copy = COPY[kind];
  const data = useLoad(loadAllMachines, []);
  const columns = useMemo<Column<IndexMachine>[]>(() => [
    { id: "name", header: "Machine", value: (m) => m.name, pinned: true, phone: 1 },
    { id: "line", header: "Line", value: (m) => m.lineName, filter: "select", phone: 2 },
    { id: "plant", header: "Plant", value: (m) => m.plantName, filter: "select", phone: 3 },
  ], []);
  return (
    <div className="mx-auto min-w-0 max-w-[1100px] space-y-4">
      <PageHeader eyebrow="Plant" title={copy.title} description={copy.description} />
      <DataTable<IndexMachine> tableId={kind === "hmi" ? "hmi-machines" : "machines"} label={copy.title}
        noun={{ one: "machine", many: "machines" }} columns={columns} rows={data.data} error={data.error}
        rowId={(m) => m.id} rowHref={(m) => machineHref(kind, m.id)} csvName={kind === "hmi" ? "hmi-screens" : "machines"}
        empty={<EmptyState title={copy.emptyTitle} body={copy.emptyBody} action={<ButtonLink href="/lines" variant="secondary">Go to lines</ButtonLink>} />} />
    </div>
  );
}
