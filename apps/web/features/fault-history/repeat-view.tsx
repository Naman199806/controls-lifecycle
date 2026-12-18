"use client";
/**
 * Repeat faults of a line (brief 242): faults that came back within 30 days of their previous fix, and whether the last fix
 * held. A fixed rule over the line's maintenance tickets; the count is the one 224's "repeat faults" KPI reads. Held means 30
 * days without a new stop after the last fix; watching means it is too soon to say.
 */
import Link from "next/link";
import { DataTable, type Column } from "@/components/ui/data-table";
import { Badge, Card, CardHeader } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { getRepeatFaults, getStats } from "./api";
import { backText, faultLabel, LAST_FIX_LABEL, LAST_FIX_TONE, lastFixNote, statsText } from "./logic";
import type { RepeatFault } from "./types";

const COLUMNS: Column<RepeatFault>[] = [
  { id: "fault", header: "Fault", value: (r) => faultLabel(r), filter: "text", cell: (r) => <span className="font-medium text-ink">{faultLabel(r)}</span>, phone: 1 },
  { id: "machine", header: "Machine", value: (r) => r.machine ?? "", filter: "select", phone: 2 },
  { id: "times", header: "Stops", value: (r) => r.times, numeric: true },
  { id: "back", header: "Came back", value: (r) => r.recurrences, numeric: true,
    cell: (r) => <span title={backText(r.days_between)}>{r.recurrences}×<span className="sr-only"> {backText(r.days_between)}</span></span>, phone: 3 },
  { id: "held", header: "Last fix", value: (r) => LAST_FIX_LABEL[r.last_fix], filter: "select",
    cell: (r) => <span title={lastFixNote(r)}><Badge tone={LAST_FIX_TONE[r.last_fix]}>{LAST_FIX_LABEL[r.last_fix]}</Badge></span> },
  { id: "last", header: "Latest stop", value: (r) => r.last_occurred_at, date: true },
  { id: "tickets", header: "Tickets", value: (r) => r.tickets.map((t) => t.label.split(" ")[0]).join(" "), sortable: false,
    cell: (r) => <span className="flex flex-wrap gap-x-2">{r.tickets.slice(-3).map((t) => <Link key={t.id} href={t.href} className="text-accent underline">{t.label.split(" ")[0]}</Link>)}</span>,
    card: (r) => <span>{r.tickets.map((t) => t.label.split(" ")[0]).join(", ")}</span> },
];

export function RepeatFaultsView({ lineId }: { lineId: string }) {
  const load = useLoad(() => getRepeatFaults(lineId), [lineId]);
  const stats = useLoad(() => getStats(), []);
  return (
    <Card data-testid="repeat-faults" aria-label="Repeat faults">
      <CardHeader title="Repeat faults" subtitle={load.data ? `${load.data.repeat_faults} ${load.data.repeat_faults === 1 ? "fault" : "faults"} came back within ${load.data.window_days} days of a fix, in the last ${load.data.lookback_days} days` : "Faults that came back within 30 days of a fix"} />
      <div className="p-4">
        <DataTable<RepeatFault> tableId="repeat-faults" label="Repeat faults" noun={{ one: "repeat fault", many: "repeat faults" }} columns={COLUMNS}
          rows={load.data?.items ?? null} error={load.error} rowId={(r) => `${r.machine_id}-${r.fault_code ?? r.alarm_text}`} csvName="repeat-faults"
          defaultSort={{ id: "back", dir: "desc" }} emptyText={{ title: "No fault came back within 30 days", body: "When one does, it is listed here with whether its last fix held." }} />
        {stats.data && <p data-testid="fix-stats" className="mt-3 text-xs text-ink-muted">{statsText(stats.data)}</p>}
      </div>
    </Card>
  );
}
