"use client";
/** Machine › Parts and documents › Parts and spares (briefs 103, 143): the machine's parts with spare count, bin and
 *  lifecycle status. No spare first. */
import { Suspense } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Answer } from "@/components/ui/page-parts";
import { Badge, ButtonLink, EmptyState, StatusPill, Table, Td, Th } from "@/components/ui/primitives";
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
  const noSpare = rows.filter((d) => data.byCat.get(d.device.catalog_number)?.match_type === "no_spare").length;
  return (
    <>
    <Answer tone={noSpare ? "bad" : "good"}>
      {noSpare ? `${noSpare} of ${rows.length} parts have no spare on the shelf.` : `Every one of the ${rows.length} parts has a spare on the shelf or a close match.`}
    </Answer>
    <Table>
      <thead><tr><Th>Catalog no.</Th><Th>Part</Th><Th>Lifecycle</Th><Th>Spare</Th><Th className="text-right">On hand</Th><Th>Bin</Th></tr></thead>
      <tbody>
        {rows.map((d) => {
          const m = data.byCat.get(d.device.catalog_number);
          const s = m ? SPARE[m.match_type] : null;
          return (
            <tr key={d.id}>
              <Td><PartChip catalog={d.device.catalog_number} href={`/devices/${encodeURIComponent(d.id)}`} /></Td>
              <Td>{d.device.name}<span className="block text-xs text-ink-muted">{d.device.vendor}</span></Td>
              <Td><StatusPill status={lifecycleOf(d.device.catalog_number, DEMO_LIFECYCLE).status} /></Td>
              <Td>{s ? <Badge tone={s.tone}>{s.label}</Badge> : <span className="text-ink-faint">Not checked</span>}</Td>
              <Td className="text-right tabular-nums">{m ? m.qty_available : "—"}</Td>
              <Td className="font-mono text-xs">{m?.bins.length ? m.bins.join(", ") : "—"}</Td>
            </tr>
          );
        })}
      </tbody>
    </Table>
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
