"use client";
/**
 * Drop-ins for the pages where a problem is seen or lives (brief 195). Those pages are owned by other briefs, so each
 * adds one line (see the PR's integration notes):
 *   <CreateTicketLink from="stop" stopId={i.id} machineId={i.machine_id} faultCode={i.fault_code} minutes={…} />
 *   <LinkedTickets kind="stop" id={i.id} />            // a stop, alarm or fix check shows the ticket(s) made from it
 *   <OpenTicketsHere machineId={m.id} />               // machine page; or lineId={l.id} for a line page
 */
import Link from "next/link";
import { ButtonLink, Card, CardHeader } from "@/components/ui/primitives";
import { KindBadge, PeopleStack, StatusBadge } from "./bits";
import { createHref, openTicketsAt, sortTickets, STATUS_LABEL, ticketsForSource } from "./logic";
import { useTickets, useToday, useViewer } from "./store";
import type { SourceKind, TicketKind } from "./types";

export function CreateTicketLink({ from, machineId, stopId, faultCode, minutes, cause, causeSource, back, kind, title, refId, variant = "secondary", children }: {
  from: "stop" | "fault" | "machine" | "alarm" | "fix_check" | "ask_the_line"; machineId?: string | null; stopId?: string | null; faultCode?: string | null; minutes?: number | null;
  cause?: string | null; causeSource?: string | null; back?: string | null; kind?: TicketKind; title?: string | null; refId?: string | null;
  variant?: "primary" | "secondary" | "ghost"; children?: string;
}) {
  const href = createHref({ from, machine: machineId, stop: stopId, fault: faultCode, minutes, cause, causeSource, back, kind, title, ref: refId });
  return <ButtonLink href={href} variant={variant}>{children ?? "New ticket"}</ButtonLink>;
}

/** The back-link: tickets that were made from this stop, alarm, fix check or machine. Renders nothing when there are none. */
export function LinkedTickets({ kind, id }: { kind: Exclude<SourceKind, "manual">; id: string }) {
  const { ready, tickets } = useTickets();
  const linked = ready ? ticketsForSource(tickets, kind, id) : [];
  if (!linked.length) return null;
  return (
    <section aria-label="Tickets from here" className="rounded-md border border-line bg-surface px-3 py-2 text-sm">
      <h3 className="text-xs font-medium text-ink-muted">Tickets from here</h3>
      <ul>
        {linked.map((o) => (
          <li key={o.id}><Link className="text-accent-strong hover:underline" href={`/tickets/${encodeURIComponent(o.id)}`}>{o.number}</Link> · {STATUS_LABEL[o.status]}{o.assignee ? ` · ${o.assignee.name}` : ""}</li>
        ))}
      </ul>
    </section>
  );
}

/** Open tickets on a machine or a line, for its page. Restricted tickets stay hidden from people who may not open them. */
export function OpenTicketsHere({ machineId, lineId, limit = 8 }: { machineId?: string; lineId?: string; limit?: number }) {
  const { ready, tickets } = useTickets();
  const viewer = useViewer();
  const today = useToday();
  if (!ready) return null;
  const open = sortTickets(openTicketsAt(tickets, { machineId, lineId }, viewer), today);
  const newHref = machineId ? createHref({ from: "machine", machine: machineId }) : "/tickets/new";
  return (
    <Card>
      <CardHeader title={`Open tickets (${open.length})`}
        actions={<><ButtonLink href="/tickets" variant="ghost" size="sm">All tickets</ButtonLink><ButtonLink href={newHref} size="sm">New ticket</ButtonLink></>} />
      {open.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">No open tickets here.</p> : (
        <ul aria-label="Open tickets here" className="divide-y divide-line">
          {open.slice(0, limit).map((t) => (
            <li key={t.id} className="flex flex-wrap items-center gap-2 px-4 py-2.5 text-sm">
              <Link href={`/tickets/${encodeURIComponent(t.id)}`} className="min-w-48 flex-1 font-medium text-ink hover:text-accent-strong hover:underline"><span className="text-ink-muted">{t.number}</span> {t.title}</Link>
              <KindBadge k={t.kind} /><StatusBadge t={t} /><PeopleStack owner={t.owner} assignees={t.assignees} />
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
