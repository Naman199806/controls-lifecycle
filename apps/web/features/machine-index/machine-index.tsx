"use client";
/** Machines and HMI screens index (brief 167; table by brief 181): the shared DataTable over the machines the caller
 *  can see, with line and plant filters, sorting, CSV export and a card per machine on a phone. Read-only. */
import { useMemo } from "react";
import { DataTable, type Column } from "@/components/ui/data-table";
import { ButtonLink, EmptyState, PageHeader } from "@/components/ui/primitives";
import { MachineBulkBar, PasteMachinesButton } from "@/features/bulk/bulk-bars";
import { useLoad } from "@/features/plants/use-load";
import { loadAllMachines } from "./load";
import { COPY, lineChoices, machineHref, type IndexKind, type IndexMachine } from "./logic";

export function MachineIndex({ kind }: { kind: IndexKind }) {
  const copy = COPY[kind];
  const data = useLoad(loadAllMachines, []);
  const columns = useMemo<Column<IndexMachine>[]>(() => [
    { id: "name", header: "Machine", value: (m) => m.name, pinned: true, phone: 1 },
    { id: "line", header: "Line", value: (m) => m.lineName, filter: "select", phone: 2 },
    { id: "plant", header: "Plant", value: (m) => m.plantName, filter: "select", phone: 3 },
    { id: "criticality", header: "Criticality", unit: "of 5", numeric: true, value: (m) => m.criticality ?? null, defaultHidden: kind === "hmi" },
  ], [kind]);
  return (
    <div className="mx-auto min-w-0 max-w-[1100px] space-y-4">
      <PageHeader eyebrow="Plant" title={copy.title} description={copy.description} />
      <DataTable<IndexMachine> tableId={kind === "hmi" ? "hmi-machines" : "machines"} label={copy.title}
        noun={{ one: "machine", many: "machines" }} columns={columns} rows={data.data} error={data.error}
        rowId={(m) => m.id} rowHref={(m) => machineHref(kind, m.id)} csvName={kind === "hmi" ? "hmi-screens" : "machines"}
        toolbar={kind === "machines" && data.data ? <PasteMachinesButton lines={lineChoices(data.data)} onDone={data.reload}
          machines={Object.fromEntries(lineChoices(data.data).map((l) => [l.id, (data.data ?? []).filter((m) => m.lineId === l.id).map((m) => m.name)]))} /> : undefined}
        selectable={kind === "machines"} bulkBar={kind === "machines" ? (_ids, clear, picked) => <MachineBulkBar rows={picked} onDone={() => { clear(); data.reload(); }} /> : undefined}
        empty={<EmptyState title={copy.emptyTitle} body={copy.emptyBody} action={<ButtonLink href="/lines" variant="secondary">Go to lines</ButtonLink>} />} />
    </div>
  );
}
