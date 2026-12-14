"use client";
/** A machine's QR page (brief 200): scan the code on the machine to see and take its open items. The QR holds only this page's address. */
import { useMemo, useSyncExternalStore } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Badge, EmptyState } from "@/components/ui/primitives";
import { Loading } from "@/components/ui/states";
import { ButtonLink } from "@/components/ui/primitives";
import { useNowMs, usePlaces, useTickets, useToday } from "../tickets/store";
import { useRoutingConfig } from "./config-store";
import { machineOpenItems, scanPath } from "./logic";
import { QueueItem } from "./queue-item";
import { qrSvg } from "./qr";
import { useIsAdmin } from "./use-admin";
import { useEscalationTick, useRoutingActions } from "./use-routing";

const noop = () => () => {};
const useOrigin = () => useSyncExternalStore(noop, () => window.location.origin, () => "");

/** The printable QR for one machine. */
export function MachineQr({ machineId, name }: { machineId: string; name: string }) {
  const origin = useOrigin();
  const svg = useMemo(() => (origin ? qrSvg(`${origin}${scanPath(machineId)}`, `QR code for ${name}: opens its open items`) : ""), [origin, machineId, name]);
  if (!svg) return null;
  return <div data-testid="machine-qr" className="inline-block rounded-lg border border-line bg-white p-2" dangerouslySetInnerHTML={{ __html: svg }} />;
}

export function ScanView({ machineId }: { machineId: string }) {
  const { cfg, ready } = useRoutingConfig();
  const { tickets, ready: tReady } = useTickets();
  const places = usePlaces();
  const actions = useRoutingActions();
  const admin = useIsAdmin();
  const today = useToday();
  const nowMs = useNowMs();
  const origin = useOrigin();
  useEscalationTick();
  if (!ready || !tReady) return <Loading label="Loading the machine…" />;
  const items = machineOpenItems(tickets, machineId);
  const name = places.data?.find((p) => p.machine_id === machineId)?.machine ?? items[0]?.machine_name ?? machineId;
  return (
    <div className="mx-auto max-w-xl space-y-4" data-testid="scan-view">
      <Breadcrumbs items={[{ label: "Tickets", href: "/tickets" }, { label: name }]} />
      <header className="space-y-1">
        <h1 className="text-xl font-semibold text-ink">{name}</h1>
        <p className="text-sm text-ink-muted">Open items on this machine. Take one to start.</p>
      </header>
      {!items.length ? (
        <EmptyState title="Nothing open on this machine" body="Report a problem and it goes to the right team." action={<ButtonLink href={`/tickets/new?machine=${encodeURIComponent(machineId)}`} variant="primary">Report a problem</ButtonLink>} />
      ) : (
        <ul className="space-y-2" aria-label="Open items on this machine">
          {items.map((t) => <QueueItem key={t.id} t={t} cfg={cfg} actions={actions} admin={admin} today={today} nowMs={nowMs} big />)}
        </ul>
      )}
      <section aria-label="Print the code" className="space-y-2 rounded-lg border border-line bg-surface p-4 print:border-0">
        <h2 className="flex items-center gap-2 text-sm font-semibold">QR code for this machine <Badge>prints</Badge></h2>
        <MachineQr machineId={machineId} name={name} />
        <p className="text-xs text-ink-muted">Print this and stick it on the machine. It opens {origin}{scanPath(machineId)}.</p>
        <button type="button" className="text-sm text-accent-strong hover:underline print:hidden" onClick={() => window.print()}>Print</button>
      </section>
    </div>
  );
}
