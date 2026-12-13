"use client";
/** The open stops of one line as the shared DataTable (brief 181): sort, filter, export, cards on a phone. Read-only. */
import Link from "next/link";
import { useMemo } from "react";
import { DataTable, type Column } from "@/components/ui/data-table";
import { severityLabel } from "@/features/focus/logic";
import type { FocusOpenStop } from "@/features/focus/types";

const enc = encodeURIComponent;

export function OpenStopsTable({ stops, lineId }: { stops: FocusOpenStop[]; lineId: string }) {
  const columns = useMemo<Column<FocusOpenStop>[]>(() => [
    { id: "title", header: "Stop", pinned: true, phone: 1, value: (s) => s.title },
    { id: "machine", header: "Machine", phone: 2, filter: "select", value: (s) => s.machine,
      cell: (s) => (s.machine_id && s.machine ? <Link href={`/machines/${enc(s.machine_id)}`} className="text-ink-muted hover:text-ink hover:underline">{s.machine}</Link> : (s.machine ?? "")),
      card: (s) => s.machine ?? "" },
    { id: "severity", header: "Severity", filter: "select", value: (s) => severityLabel(s.severity), sortValue: (s) => s.severity },
    { id: "fault", header: "Fault code", value: (s) => s.fault_code },
    { id: "since", header: "Since", date: true, phone: 3, value: (s) => s.started_at },
  ], []);
  return (
    <div className="p-3">
      <DataTable<FocusOpenStop> tableId={`line-open-stops`} label="Open stops" noun={{ one: "open stop", many: "open stops" }}
        columns={columns} rows={stops} rowId={(s) => s.id} rowHref={(s) => `/incidents/${enc(s.id)}`}
        csvName={`open-stops-${lineId}`} maxHeightClass="max-h-[50vh]" />
    </div>
  );
}
