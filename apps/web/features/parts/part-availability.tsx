"use client";
/**
 * PartAvailability: "do we have one, and is it still made?" with the same answer on every screen.
 * Compact (one line under a part) and full (a card on the device page). Zero stock is said, never hidden.
 * Actions are the same four, with the same labels, everywhere. Read-only: "Add to work order" copies a line
 * to paste into the CMMS; nothing is written to it.
 */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, ButtonLink, Button, Card, CardHeader, CatalogNo, Skeleton, StatusPill, cx } from "@/components/ui/primitives";
import { machineHref } from "./links";
import { belowMin, installedSummary, partActions, workOrderLine, type PartAction } from "./logic";
import { stockOnly } from "./part-facts";
import type { PartAvailabilityItem, PartContext } from "./types";
import { usePartAvailability } from "./use-part-availability";

export interface PartAvailabilityProps {
  catalogNumber: string;
  /** Count this plant's storerooms as on the shelf; null counts every plant. */
  plantId: string | null | undefined;
  /** Where the part is shown: deep links carry it. */
  from: PartContext;
  variant?: "compact" | "full";
  /** The device this part is on, when the screen knows it: "Check replacement" opens its rule verdict. */
  deviceId?: string | null;
  /** Actions to leave out on a screen that already is that action (e.g. "spares" on the spares page). */
  hide?: PartAction["key"][];
  /** Quantity for the "Add to work order" line. */
  qty?: number;
  /** Inside a card that already shows the lifecycle chip / the lead time (brief 162: each fact once per card). */
  hideLifecycle?: boolean;
  hideLeadTime?: boolean;
}

export function PartAvailability({ catalogNumber, plantId, from, variant = "compact", deviceId, hide = [], qty = 1, hideLifecycle, hideLeadTime }: PartAvailabilityProps) {
  const s = usePartAvailability(catalogNumber, plantId);
  if (s.state === "loading") {
    return variant === "full"
      ? <Card aria-busy="true"><CardHeader title="Availability" /><div className="space-y-2 px-4 py-3"><Skeleton className="h-5 w-2/3" /><Skeleton className="h-5 w-1/2" /><Skeleton className="h-8 w-full" /></div></Card>
      : <div role="status" aria-busy="true" aria-label={`Loading availability of ${catalogNumber}`} className="flex gap-2"><Skeleton className="h-5 w-24" /><Skeleton className="h-5 w-44" /></div>;
  }
  if (s.state === "error") return <ErrorNotice error={s.error} className="text-xs" />;
  const item = s.item;
  const actions = partActions({ catalog: catalogNumber, plantId: plantId ?? null, from, item, deviceId }).filter((a) => !hide.includes(a.key));
  return variant === "full"
    ? <FullView item={item} catalog={catalogNumber} actions={actions} qty={qty} />
    : <CompactView item={item} catalog={catalogNumber} actions={actions} qty={qty} hideLifecycle={hideLifecycle} hideLeadTime={hideLeadTime} />;
}

function StockLine({ item, noLead }: { item: PartAvailabilityItem; noLead?: boolean }) {
  const zero = item.on_shelf_total === 0;
  return (
    <span className={cx("text-sm", zero ? "font-medium text-danger" : "text-ink")} data-on-shelf-total={item.on_shelf_total}>
      <span className="text-ink-muted">On the shelf: </span>{noLead ? stockOnly(item) : item.summary}
      {belowMin(item) && <span className="ml-1"><Badge tone="danger">below min {item.spare_policy?.min_qty}</Badge></span>}
    </span>
  );
}

function LifecycleBit({ item }: { item: PartAvailabilityItem }) {
  const lc = item.lifecycle;
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className="sr-only">Lifecycle: </span>
      <StatusPill status={lc.status} label={lc.label} />
      {lc.source_url
        ? <a href={lc.source_url} target="_blank" rel="noreferrer" className="text-xs text-ink-muted underline underline-offset-2 hover:text-ink">Source</a>
        : <span className="text-xs text-ink-faint">No confirmed record</span>}
    </span>
  );
}

function CompactView({ item, catalog, actions, qty, hideLifecycle, hideLeadTime }: {
  item: PartAvailabilityItem; catalog: string; actions: PartAction[]; qty: number; hideLifecycle?: boolean; hideLeadTime?: boolean;
}) {
  const installed = installedSummary(item.installed_on);
  return (
    <div data-testid="part-availability" data-catalog={catalog} className="space-y-1.5 rounded-md bg-surface-sunken px-3 py-2">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        {!hideLifecycle && <LifecycleBit item={item} />}
        <StockLine item={item} noLead={hideLeadTime} />
        {item.other_plants_summary && <span className="text-xs text-ink-muted">· {item.other_plants_summary}</span>}
        {item.other_series_on_shelf > 0 && <span className="text-xs text-ink-muted">· {item.other_series_on_shelf} in another series (not counted)</span>}
        {installed && <span className="text-xs text-ink-muted">· {installed}</span>}
      </div>
      <Actions actions={actions} catalog={catalog} item={item} qty={qty} size="sm" />
    </div>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-1 gap-1 border-b border-line py-2 last:border-b-0 sm:grid-cols-[9rem_minmax(0,1fr)]">
      <dt className="text-xs font-medium text-ink-muted">{label}</dt>
      <dd className="min-w-0 text-sm text-ink">{children}</dd>
    </div>
  );
}

function FullView({ item, catalog, actions, qty }: { item: PartAvailabilityItem; catalog: string; actions: PartAction[]; qty: number }) {
  return (
    <Card data-testid="part-availability" data-catalog={catalog} aria-label={`Availability of ${catalog}`}>
      <CardHeader title="Availability" subtitle={<>Storeroom stock, installed base and lifecycle for <CatalogNo>{catalog}</CatalogNo></>} />
      <dl className="px-4 py-1">
        <Row label="On the shelf">
          <StockLine item={item} />
          {item.on_shelf.length > 1 && (
            <ul className="mt-1 space-y-0.5 text-xs text-ink-muted">
              {item.on_shelf.map((l) => <li key={`${l.storeroom_id}-${l.bin}`} className="tabular-nums">{l.quantity} in {l.storeroom_name}{l.bin ? ` (bin ${l.bin})` : ""}</li>)}
            </ul>
          )}
          {item.other_series_on_shelf > 0 && <p className="mt-1 text-xs text-ink-muted">{item.other_series_on_shelf} in another series: not counted until a rule verdict says it fits.</p>}
        </Row>
        <Row label="Other plants">{item.other_plants_summary ?? <span className="text-ink-muted">None</span>}</Row>
        <Row label="Installed on">
          {item.installed_on.length === 0 ? <span className="text-ink-muted">Not on any machine</span> : (
            <ul className="flex flex-wrap gap-x-3 gap-y-1">
              {item.installed_on.map((m) => (
                <li key={m.machine_id}>
                  <Link href={machineHref(m.machine_id)} className="underline underline-offset-2 hover:text-accent-strong">{m.machine_name}</Link>
                  <span className="text-ink-muted"> · {m.count} · {m.plant_name}</span>
                </li>
              ))}
            </ul>
          )}
        </Row>
        <Row label="Lifecycle"><LifecycleBit item={item} />{item.lifecycle.last_time_buy && <span className="ml-2 text-xs text-ink-muted">Last-time buy {item.lifecycle.last_time_buy}</span>}</Row>
        <Row label="Spare policy">{item.spare_policy?.min_qty != null ? <>Min {item.spare_policy.min_qty} <span className="text-xs text-ink-faint">({item.spare_policy.source})</span></> : <span className="text-ink-muted">Not set</span>}</Row>
        <Row label="Lead time">{item.lead_time ? <>{item.lead_time.days} days <a href={item.lead_time.source} target="_blank" rel="noreferrer" className="text-xs text-ink-muted underline underline-offset-2 hover:text-ink">Datasheet</a></> : <span className="text-ink-muted">Not known</span>}</Row>
      </dl>
      <div className="border-t border-line px-4 py-3"><Actions actions={actions} catalog={catalog} item={item} qty={qty} size="md" /></div>
    </Card>
  );
}

function Actions({ actions, catalog, item, qty, size }: { actions: PartAction[]; catalog: string; item: PartAvailabilityItem; qty: number; size: "sm" | "md" }) {
  const [copied, setCopied] = useState(false);
  // No clipboard (plain-http plant LAN, permission denied): show the line to copy by hand instead of doing nothing.
  const [manual, setManual] = useState<string | null>(null);
  async function copy() {
    const line = workOrderLine(catalog, item, qty);
    try {
      await navigator.clipboard.writeText(line);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setManual(line);
    }
  }
  return (
    <div role="group" className="flex flex-wrap items-center gap-1.5" aria-label={`Next steps for ${catalog}`}>
      {actions.map((a) => {
        if (a.key === "work_order") {
          return (
            <Button key={a.key} size={size} variant="ghost" onClick={() => void copy()}
              title="Copies the part line to paste into your work order. Nothing is sent to the CMMS.">
              {copied ? "Copied for the work order" : a.label}
            </Button>
          );
        }
        if (!a.href) return null;
        return <ButtonLink key={a.key} size={size} variant={a.key === "alternative" ? "secondary" : "ghost"} href={a.href}>{a.label}</ButtonLink>;
      })}
      {manual && (
        <p role="status" className="w-full text-xs text-ink-muted">
          Copy this line into the work order: <span className="select-all font-mono text-ink">{manual}</span>
        </p>
      )}
    </div>
  );
}
