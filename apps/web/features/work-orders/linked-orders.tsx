"use client";
/**
 * Drop-ins for the pages where a problem is seen (a stop, a fault, a machine). They live here, in the work-orders
 * feature, so those pages only add one line each (see the PR's integration notes):
 *   <CreateWorkOrderLink from="stop" stopId={i.id} machineId={i.machine_id} faultCode={i.fault_code} minutes={…} />
 *   <LinkedWorkOrders kind="stop" id={i.id} />    // the stop shows its order(s)
 */
import Link from "next/link";
import { ButtonLink } from "@/components/ui/primitives";
import { createHref, ordersForSource, STATUS_LABEL } from "./orders-logic";
import { useOrders } from "./orders-store";
import type { SourceKind } from "./orders-types";

export function CreateWorkOrderLink({ from, machineId, stopId, faultCode, minutes, cause, causeSource, back, variant = "secondary", children }: {
  from: "stop" | "fault" | "machine"; machineId?: string | null; stopId?: string | null; faultCode?: string | null; minutes?: number | null;
  cause?: string | null; causeSource?: string | null; back?: string | null; variant?: "primary" | "secondary" | "ghost"; children?: string;
}) {
  const href = createHref({ from, machine: machineId, stop: stopId, fault: faultCode, minutes, cause, causeSource, back });
  return <ButtonLink href={href} variant={variant}>{children ?? "Create work order"}</ButtonLink>;
}

/** The back-link: orders that were made from this stop, fault or machine. Renders nothing when there are none. */
export function LinkedWorkOrders({ kind, id }: { kind: Exclude<SourceKind, "manual">; id: string }) {
  const { ready, orders } = useOrders();
  const linked = ready ? ordersForSource(orders, kind, id) : [];
  if (!linked.length) return null;
  return (
    <section aria-label="Work orders from here" className="rounded-md border border-line bg-surface px-3 py-2 text-sm">
      <h3 className="text-xs font-medium text-ink-muted">Work orders from here</h3>
      <ul>
        {linked.map((o) => (
          <li key={o.id}><Link className="text-accent-strong hover:underline" href={`/work-orders/${encodeURIComponent(o.id)}`}>{o.number}</Link> · {STATUS_LABEL[o.status]}{o.assignee ? ` · ${o.assignee.name}` : ""}</li>
        ))}
      </ul>
    </section>
  );
}
