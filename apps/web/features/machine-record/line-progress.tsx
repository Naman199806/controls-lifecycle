"use client";
/** How complete the machine records are across one line: "Filler line 1: 14 of 27", machines with class A criticality
 *  first, each with what is missing and a link to fill it. Used on the machine's Record tab; any line page can show it. */
import Link from "next/link";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Card, CardHeader, Table, Td, Th } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getLineRecords } from "./api";
import { lineCompleteness } from "./logic";

export function LineRecordProgress({ lineId, lineName, currentMachineId, version }: { lineId: string; lineName: string; currentMachineId?: string; version?: unknown }) {
  const data = useLoad(async () => lineCompleteness(await getLineRecords(lineId)), [lineId, version]);
  if (data.error != null) return <ErrorNotice error={data.error} />;
  if (!data.data) return <SkeletonRows rows={3} label="Loading line completeness" />;
  const l = data.data;
  return (
    <Card aria-label="Line record completeness" id="record-line">
      <CardHeader title={`${lineName}: ${l.done} of ${l.total}`}
        subtitle={`${l.complete} of ${l.machines.length} machines have a complete record. Critical machines (class A) come first.`} />
      <div className="overflow-x-auto">
        <Table aria-label="Records by machine">
          <thead><tr><Th>Machine</Th><Th>Class</Th><Th>Record</Th><Th>What&apos;s missing</Th></tr></thead>
          <tbody>
            {l.machines.map((m) => (
              <tr key={m.machineId}>
                <Td><Link className="font-medium text-accent-strong hover:underline" href={`/machines/${encodeURIComponent(m.machineId)}/record`}>{m.name}</Link>{m.machineId === currentMachineId && <span className="ml-1 text-xs text-ink-muted">(this one)</span>}</Td>
                <Td><Badge tone={m.cls === "A" ? "danger" : "neutral"}>{m.cls}</Badge></Td>
                <Td><span className="tabular-nums">{m.done} of {m.total}</span></Td>
                <Td>{m.missing.length === 0 ? <span className="text-xs text-ink-muted">Complete</span> : (
                  <ul className="flex flex-wrap gap-1.5">
                    {m.missing.slice(0, 3).map((c) => (
                      <li key={c.key}><Link className="rounded border border-line px-1.5 py-0.5 text-xs text-ink hover:bg-surface-sunken" href={`/machines/${encodeURIComponent(m.machineId)}/record#record-${c.section}`}>{c.label}</Link></li>
                    ))}
                    {m.missing.length > 3 && <li className="text-xs text-ink-muted">+{m.missing.length - 3} more</li>}
                  </ul>)}</Td>
              </tr>
            ))}
          </tbody>
        </Table>
      </div>
    </Card>
  );
}
