"use client";
/** Machine › Parts › Parts and spares (brief 103): the machine's devices with storeroom coverage. */
import Link from "next/link";
import { Suspense } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, ButtonLink, CatalogNo, EmptyState, Table, Td, Th } from "@/components/ui/primitives";
import { MachinePage } from "@/features/machines/machine-page";
import { listMachineDevices, machineCoverage } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";

const SPARE: Record<string, { label: string; tone: "success" | "info" | "danger" }> = {
  exact: { label: "On the shelf", tone: "success" },
  series_mismatch: { label: "Series mismatch", tone: "info" },
  no_spare: { label: "No spare", tone: "danger" },
};

function PartRows({ machineId }: { machineId: string }) {
  const { data, error } = useLoad(async () => {
    const [devices, matches] = await Promise.all([listMachineDevices(machineId), machineCoverage(machineId)]);
    return { devices, byCat: new Map(matches.map((m) => [m.catalog_number, m])) };
  }, [machineId]);
  if (error != null) return <ErrorNotice error={error} />;
  if (!data) return <SkeletonRows rows={5} label="Loading parts" />;
  if (!data.devices.length) {
    return <EmptyState title="No parts listed for this machine yet" body="Upload its PLC project or import your asset register to list its devices."
      action={<ButtonLink href="/add-data" variant="primary">Add data</ButtonLink>} />;
  }
  const order = { no_spare: 0, series_mismatch: 1, exact: 2 } as Record<string, number>;
  const rows = [...data.devices].sort((a, b) =>
    (order[data.byCat.get(a.device.catalog_number)?.match_type ?? ""] ?? 3) - (order[data.byCat.get(b.device.catalog_number)?.match_type ?? ""] ?? 3));
  return (
    <Table>
      <thead><tr><Th>Catalog no.</Th><Th>Device</Th><Th>Vendor</Th><Th>Spare</Th><Th className="text-right">On hand</Th></tr></thead>
      <tbody>
        {rows.map((d) => {
          const m = data.byCat.get(d.device.catalog_number);
          const s = m ? SPARE[m.match_type] : null;
          return (
            <tr key={d.id}>
              <Td><Link href={`/devices/${encodeURIComponent(d.id)}`} className="hover:underline"><CatalogNo>{d.device.catalog_number}</CatalogNo></Link></Td>
              <Td>{d.device.name}</Td>
              <Td className="text-ink-muted">{d.device.vendor}</Td>
              <Td>{s ? <Badge tone={s.tone}>{s.label}</Badge> : <span className="text-ink-faint">Not checked</span>}</Td>
              <Td className="text-right tabular-nums">{m ? m.qty_available : "—"}</Td>
            </tr>
          );
        })}
      </tbody>
    </Table>
  );
}

export default function MachinePartsPage() {
  return (
    <Suspense fallback={<SkeletonRows rows={5} />}>
      <MachinePage title="Parts and spares" description="Every device on this machine and whether a spare is on the shelf. No spare first."
        action={(m) => <ButtonLink href={`/sourcing/new?machine=${encodeURIComponent(m.id)}`} variant="primary">Get quotes</ButtonLink>}>
        {({ machine }) => <PartRows machineId={machine.id} />}
      </MachinePage>
    </Suspense>
  );
}
