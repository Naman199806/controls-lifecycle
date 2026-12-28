"use client";
/** Per-machine reliability of the line: MTBF, MTTR, failure pattern. "Not enough data" is said, never a number. */
import Link from "next/link";
import { Badge, Table, Td, Th } from "@/components/ui/primitives";
import { PATTERN_LABEL, hours } from "./logic";
import type { MachineReliability } from "./types";

function Pattern({ m }: { m: MachineReliability }) {
  if (m.fit.status !== "ok") return <span className="text-ink-faint">Not enough data</span>;
  return (
    <span className="whitespace-nowrap">
      {PATTERN_LABEL[m.fit.pattern]} <span className="text-ink-faint tabular-nums">β {m.fit.beta?.toFixed(2)}</span>
    </span>
  );
}

export function ReliabilityTable({ machines }: { machines: MachineReliability[] }) {
  const rows = [...machines].sort((a, b) => b.stats.failures - a.stats.failures || a.machine_name.localeCompare(b.machine_name));
  return (
    <>
      <div className="hidden md:block">
        <Table>
          <thead>
            <tr><Th>Machine</Th><Th className="text-right">Failures</Th><Th className="text-right">MTBF</Th>
              <Th className="text-right">Repair time on work orders</Th><Th>Failure pattern</Th><Th className="text-right">PM tasks</Th>
              <Th className="text-right">Open</Th></tr>
          </thead>
          <tbody>
            {rows.map((m) => (
              <tr key={m.machine_id}>
                <Td><Link className="font-medium hover:underline" href={`/machines/${encodeURIComponent(m.machine_id)}`}>{m.machine_name}</Link></Td>
                <Td className="text-right tabular-nums">{m.stats.failures}</Td>
                <Td className="text-right tabular-nums" title={m.stats.message}>
                  {m.stats.mtbf_hours == null ? <span className="text-ink-faint">Not enough data</span> : hours(m.stats.mtbf_hours)}
                </Td>
                <Td className="text-right tabular-nums">{m.stats.mttr_minutes == null ? "—" : `${Math.round(m.stats.mttr_minutes)} min`}</Td>
                <Td title={m.fit.message}><Pattern m={m} /></Td>
                <Td className="text-right tabular-nums">
                  {m.tasks}{m.suggested_tasks > 0 && <span className="ml-1 text-xs text-ink-faint">+{m.suggested_tasks} suggested</span>}
                </Td>
                <Td className="text-right">{m.open_recommendations > 0 ? <Badge tone="accent">{m.open_recommendations}</Badge> : <span className="text-ink-faint">0</span>}</Td>
              </tr>
            ))}
          </tbody>
        </Table>
      </div>
      <ul className="space-y-2 md:hidden">
        {rows.map((m) => (
          <li key={m.machine_id} className="rounded-lg border border-line bg-surface px-4 py-3">
            <div className="flex items-center justify-between gap-2">
              <Link className="font-medium" href={`/machines/${encodeURIComponent(m.machine_id)}`}>{m.machine_name}</Link>
              {m.open_recommendations > 0 && <Badge tone="accent">{m.open_recommendations} open</Badge>}
            </div>
            <dl className="mt-2 grid grid-cols-3 gap-2 text-sm">
              <div><dt className="text-xs text-ink-muted">Failures</dt><dd className="tabular-nums">{m.stats.failures}</dd></div>
              <div><dt className="text-xs text-ink-muted">MTBF</dt><dd className="tabular-nums">{m.stats.mtbf_hours == null ? "Not enough data" : hours(m.stats.mtbf_hours)}</dd></div>
              <div><dt className="text-xs text-ink-muted">Pattern</dt><dd><Pattern m={m} /></dd></div>
            </dl>
          </li>
        ))}
      </ul>
    </>
  );
}
