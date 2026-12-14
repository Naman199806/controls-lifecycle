"use client";
/**
 * Settings › Notifications › Delivery log (brief 109, owners and admins): what was sent, what failed and why, what
 * was held (quiet hours, alert floods) or folded into a digest. A failed delivery can be queued again; a failing
 * webhook never blocks the other channels.
 */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Select, Stat, Table, Td, Th } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { listDeliveries, retryDelivery } from "./api";
import { canRetry, CHANNEL_LABEL, KIND_LABEL, logCounts, STATUS_LABEL, statusText, statusTone, type Delivery, type DeliveryStatus } from "./logic";

const FILTERS: (DeliveryStatus | "")[] = ["", "failed", "sent", "held", "pending", "bundled"];
const when = (iso: string) => new Date(iso).toISOString().slice(0, 16).replace("T", " ") + " UTC";
const recipient = (d: Delivery) => (d.user_id ? (d.channel === "in_app" ? "In app" : "Member") : "Team channel");

export function DeliveryLog() {
  const [status, setStatus] = useState<DeliveryStatus | "">("");
  const log = useLoad(() => listDeliveries(status || null), [status]);
  const [error, setError] = useState<unknown>(null);
  const retry = async (d: Delivery) => {
    setError(null);
    try { await retryDelivery(d.id); log.reload(); } catch (e) { setError(e); }
  };
  const items = log.data?.items ?? null;
  const counts = items ? logCounts(items) : null;
  return (
    <Card>
      <CardHeader title="Delivery log" subtitle="Owners and admins. The last 50 messages on every channel: sent, retried, failed, held or bundled."
        actions={
          <Select aria-label="Filter by status" className="w-40" value={status} onChange={(e) => setStatus(e.target.value as DeliveryStatus | "")}>
            {FILTERS.map((f) => <option key={f} value={f}>{f ? STATUS_LABEL[f] : "All statuses"}</option>)}
          </Select>
        } />
      <div className="space-y-4 p-4">
        {counts && !status && (
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Stat label="Sent" value={counts.sent} />
            <Stat label="Failed" value={counts.failed} tone={counts.failed ? "danger" : undefined} hint="Retry from the list" />
            <Stat label="Held" value={counts.held} hint="Quiet hours or alert flood" />
            <Stat label="Retrying" value={counts.pending} tone={counts.pending ? "accent" : undefined} hint="Tried again with growing waits" />
          </div>
        )}
        {(log.error ?? error) != null && <ErrorNotice error={log.error ?? error} />}
        {!items && log.error == null ? <SkeletonRows rows={5} label="Loading the delivery log" />
          : items && items.length === 0 ? (
            <EmptyState title={status ? `No ${STATUS_LABEL[status as DeliveryStatus].toLowerCase()} deliveries` : "Nothing sent yet"}
              body="Reports and alerts show up here once the worker sends them: end of shift, daily, weekly and alerts." />
          ) : items && (
            <>
              <div className="hidden md:block">
                <Table>
                  <thead><tr><Th>Status</Th><Th>Message</Th><Th>Channel</Th><Th>When</Th><Th>Error</Th><Th className="w-24"><span className="sr-only">Actions</span></Th></tr></thead>
                  <tbody>
                    {items.map((d) => (
                      <tr key={d.id}>
                        <Td><Badge tone={statusTone(d.status)}>{statusText(d)}</Badge></Td>
                        <Td><div className="font-medium">{d.subject}</div><div className="text-xs text-ink-muted">{KIND_LABEL[d.kind]}</div></Td>
                        <Td>{CHANNEL_LABEL[d.channel]}<div className="text-xs text-ink-muted">{recipient(d)}</div></Td>
                        <Td className="whitespace-nowrap text-ink-muted tabular-nums">{when(d.created_at)}</Td>
                        <Td className="text-danger">{d.error ?? ""}{d.attempts > 1 && <div className="text-xs text-ink-muted">{d.attempts} attempts</div>}{d.status === "pending" && d.next_attempt_at && <div className="text-xs text-ink-muted">next try {when(d.next_attempt_at)}</div>}</Td>
                        <Td>{canRetry(d) && <Button size="sm" onClick={() => void retry(d)}>Retry</Button>}</Td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              </div>
              <ul className="space-y-2 md:hidden">
                {items.map((d) => (
                  <li key={d.id} className="rounded-md border border-line p-3">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium text-ink">{d.subject}</p>
                        <p className="text-xs text-ink-muted">{KIND_LABEL[d.kind]} · {CHANNEL_LABEL[d.channel]} · {recipient(d)}</p>
                      </div>
                      <Badge tone={statusTone(d.status)}>{statusText(d)}</Badge>
                    </div>
                    <p className="mt-1 text-xs text-ink-faint tabular-nums">{when(d.created_at)}</p>
                    {d.error && <p className="mt-1 text-xs text-danger">{d.error}</p>}
                    {canRetry(d) && <Button className="mt-2" onClick={() => void retry(d)}>Retry</Button>}
                  </li>
                ))}
              </ul>
            </>
          )}
      </div>
    </Card>
  );
}
