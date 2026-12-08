"use client";
/**
 * Line › Performance › PMs due (brief 104): a roll-up of the PM plans, which now live on each machine. One row per
 * machine with what is overdue, due today and due this week, linking down to Machine › Maintenance › PM plan.
 * The line page never hosts the machine tool itself.
 */
import Link from "next/link";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, EmptyState, Table, Td, Th } from "@/components/ui/primitives";
import { listTasks } from "@/features/pm/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { dueByMachine } from "@/features/machines/pm-due";

const enc = encodeURIComponent;

export function LinePmRollup({ lineId, machines, today = new Date() }: { lineId: string; machines: { id: string; name: string }[]; today?: Date }) {
  const tasks = useLoad(() => listTasks(lineId), [lineId]);
  if (tasks.error != null) return <ErrorNotice error={tasks.error} />;
  if (!tasks.data) return <SkeletonRows rows={4} label="Loading PM tasks" />;
  const names = Object.fromEntries(machines.map((m) => [m.id, m.name]));
  const rows = dueByMachine(tasks.data, today, names);
  const without = machines.filter((m) => !rows.some((r) => r.machineId === m.id));
  if (!rows.length && !machines.length) return <EmptyState title="No machines on this line yet" body="Add machines on the line overview; each gets its own PM plan." />;
  return (
    <div className="space-y-3">
      <Table>
          <thead><tr><Th>Machine</Th><Th className="text-right">Overdue</Th><Th className="text-right">Due today</Th><Th className="text-right">Due this week</Th><Th className="text-right">Never recorded</Th><Th className="text-right">Active tasks</Th><Th><span className="sr-only">Open</span></Th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.machineId}>
                <Td><Link className="font-medium text-ink hover:underline" href={`/machines/${enc(r.machineId)}/pm`}>{r.machineName}</Link></Td>
                <Td className="text-right tabular-nums">{r.overdue ? <Badge tone="danger">{r.overdue}</Badge> : "0"}</Td>
                <Td className="text-right tabular-nums">{r.today ? <Badge tone="accent">{r.today}</Badge> : "0"}</Td>
                <Td className="text-right tabular-nums">{r.soon}</Td>
                <Td className="text-right tabular-nums">{r.neverDone}</Td>
                <Td className="text-right tabular-nums">{r.tasks}</Td>
                <Td><Link className="text-sm text-accent-strong hover:underline" href={`/machines/${enc(r.machineId)}/pm`}>PM plan</Link></Td>
              </tr>
            ))}
            {without.map((m) => (
              <tr key={m.id}>
                <Td><Link className="font-medium text-ink hover:underline" href={`/machines/${enc(m.id)}/pm`}>{m.name}</Link></Td>
                <Td className="text-right text-ink-muted" colSpan={5}>No active PM tasks</Td>
                <Td><Link className="text-sm text-accent-strong hover:underline" href={`/machines/${enc(m.id)}/pm`}>PM plan</Link></Td>
              </tr>
            ))}
          </tbody>
      </Table>
      <p className="text-xs text-ink-faint">Due = last done + interval (calendar days). Tasks by operating hours need the hour meter and show on the machine. PM plans, recommendations and PFMEA rows live on each machine.</p>
    </div>
  );
}
