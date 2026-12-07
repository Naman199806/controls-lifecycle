import Link from "next/link";
import { EmptyState, StatusPill, Table, Td, Th } from "@/components/ui/primitives";
import type { MachineSummary } from "./rollup";

function machineMeta(m: MachineSummary["machine"]): string {
  const parts = [m.criticality != null ? `Criticality ${m.criticality}` : "Criticality not set"];
  if (m.downtime_cost_per_hour != null) parts.push(`$${m.downtime_cost_per_hour.toLocaleString("en-US")}/h`);
  return parts.join(" · ");
}

function Coverage({ s }: { s: MachineSummary }) {
  const c = s.coverage;
  if (c.total === 0) return <span className="text-ink-faint">—</span>;
  return (
    <span className="tabular-nums">
      <span className="font-medium text-ink">{c.coveredPct}%</span>
      <span className="text-ink-muted"> covered</span>
      {c.no_spare + c.series_mismatch > 0 && <span className="text-danger"> · {c.no_spare + c.series_mismatch} no spare</span>}
    </span>
  );
}

function Worst({ s }: { s: MachineSummary }) {
  return s.worst ? <StatusPill status={s.worst} /> : <span className="text-ink-faint">No devices</span>;
}

/** Machines with device counts, worst lifecycle status and spare coverage. Table at md+, cards below. */
export function MachineTable({ rows, lineName, empty }: {
  rows: MachineSummary[]; lineName?: (lineId: string) => string | undefined; empty: { title: string; body: string };
}) {
  if (rows.length === 0) return <EmptyState title={empty.title} body={empty.body} />;
  const href = (id: string) => `/machines/${encodeURIComponent(id)}`;
  return (
    <>
      <div className="hidden md:block">
        <Table>
          <thead>
            <tr>
              <Th>Machine</Th>
              {lineName && <Th>Line</Th>}
              <Th className="text-right">Devices</Th>
              <Th>Worst status</Th>
              <Th>Spares coverage</Th>
            </tr>
          </thead>
          <tbody>
            {rows.map((s) => (
              <tr key={s.machine.id} className="hover:bg-surface-sunken">
                <Td>
                  <Link className="font-medium text-ink hover:text-accent-strong hover:underline" href={href(s.machine.id)}>{s.machine.name}</Link>
                  <div className="text-xs text-ink-muted">{machineMeta(s.machine)}</div>
                </Td>
                {lineName && <Td className="text-ink-muted">{lineName(s.machine.line_id) ?? "—"}</Td>}
                <Td className="text-right tabular-nums">{s.devices}</Td>
                <Td><Worst s={s} /></Td>
                <Td><Coverage s={s} /></Td>
              </tr>
            ))}
          </tbody>
        </Table>
      </div>
      <ul className="space-y-2 md:hidden">
        {rows.map((s) => (
          <li key={s.machine.id}>
            <Link href={href(s.machine.id)} className="block min-h-10 rounded-lg border border-line bg-surface px-4 py-3 shadow-card">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="truncate font-medium text-ink">{s.machine.name}</div>
                  <div className="text-xs text-ink-muted">{lineName ? `${lineName(s.machine.line_id) ?? "—"} · ` : ""}{machineMeta(s.machine)}</div>
                </div>
                <Worst s={s} />
              </div>
              <div className="mt-2 flex justify-between text-xs">
                <span className="tabular-nums text-ink-muted">{s.devices} devices</span>
                <Coverage s={s} />
              </div>
            </Link>
          </li>
        ))}
      </ul>
    </>
  );
}
