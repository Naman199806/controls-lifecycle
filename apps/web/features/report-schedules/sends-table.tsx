"use client";
/** The send log: what went out, to whom, whether it was delivered, with a retry for a failed one. The shared DataTable (brief 250). */
import { useMemo, useState } from "react";
import { DataTable, type Column } from "@/components/ui/data-table";
import { Badge, Button } from "@/components/ui/primitives";
import { CHANNEL_SHORT, SEND_LABEL, canRetry, sendTone } from "./logic";
import type { PackInfo, Send } from "./types";

export function SendsTable({ sends, packs, everyone, names, onRetry }: {
  sends: Send[] | null; packs: PackInfo[]; everyone: boolean; names?: Record<string, string>; onRetry: (id: string) => Promise<void>;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const title = (k: string) => packs.find((p) => p.key === k)?.title ?? k;
  const columns = useMemo<Column<Send>[]>(() => [
    { id: "subject", header: "Report", pinned: true, phone: 1, value: (s) => s.subject || title(s.pack_key) },
    ...(everyone ? [{ id: "to", header: "To", phone: 2, filter: "select" as const, value: (s: Send) => names?.[s.user_id] ?? s.user_id.slice(0, 8) }] : []),
    { id: "channel", header: "Channel", filter: "select", value: (s) => CHANNEL_SHORT[s.channel] },
    { id: "status", header: "Delivery", filter: "select", phone: 3, value: (s) => SEND_LABEL[s.status],
      cell: (s) => <Badge tone={sendTone(s.status)}>{SEND_LABEL[s.status]}</Badge> },
    { id: "when", header: "Scheduled", date: true, value: (s) => s.scheduled_for },
    { id: "error", header: "What went wrong", value: (s) => s.error ?? "" },
    { id: "retry", header: "", sortable: false, value: () => "",
      cell: (s) => canRetry(s) ? (
        <Button size="sm" disabled={busy === s.id} onClick={(e) => { e.stopPropagation(); setBusy(s.id); void onRetry(s.id).finally(() => setBusy(null)); }}
          aria-label={`Retry ${s.subject || title(s.pack_key)}`}>Retry</Button>
      ) : null,
      card: (s) => canRetry(s) ? <span className="text-xs text-ink-muted">Open on a computer to retry</span> : null },
  // eslint-disable-next-line react-hooks/exhaustive-deps
  ], [everyone, busy, names, packs]);
  return (
    <DataTable<Send> tableId={everyone ? "report-sends-all" : "report-sends"} label="Report sends" noun={{ one: "send", many: "sends" }} columns={columns}
      rows={sends} rowId={(s) => s.id} csvName="report-sends"
      emptyText={{ title: "Nothing sent yet", body: "Reports you subscribe to show here once they go out." }} />
  );
}
