"use client";
/**
 * Sourcing for ONE line (line-first): its RFQs and what is on order. The plant view below is only a roll-up of lines.
 * `LineSourcingPanel` is also what `/lines/[id]/sourcing` mounts (see the PR's integration notes).
 */
import Link from "next/link";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, ButtonLink, Card, CardHeader, EmptyState, Stat } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getLineSourcing, getPlantSourcing } from "./api";
import { STATUS_STYLE, getQuotesHref, rfqHref, sourcingHref } from "./logic";
import type { OnOrderItem, RfqSummary } from "./types";

const SOURCE_LABEL: Record<string, string> = {
  spares: "from Spares", lifecycle: "from Lifecycle", device: "from a device", selection: "from Select a part",
  troubleshoot: "from Troubleshoot", retrofit: "from Retrofit", cad: "from CAD parts", proposal: "from a proposal",
  manual: "from a manual", work_order: "from a work order", other: "",
};

function RfqRow({ r }: { r: RfqSummary }) {
  const s = STATUS_STYLE[r.status];
  return (
    <li>
      <Link href={rfqHref(r.id)} className="block px-4 py-3 hover:bg-surface-sunken focus:outline-none focus:ring-2 focus:ring-inset focus:ring-accent">
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge tone={s.tone}>{s.label}</Badge>
          <span className="font-mono text-xs text-ink-muted">{r.ref}</span>
          {r.source && SOURCE_LABEL[r.source] && <span className="text-xs text-ink-faint">{SOURCE_LABEL[r.source]}</span>}
        </div>
        <p className="mt-1 text-sm font-semibold text-ink">{r.title}</p>
        <p className="text-xs text-ink-muted">{[r.machine_name, `opened ${r.created_at.slice(0, 10)}`].filter(Boolean).join(" · ")}</p>
      </Link>
    </li>
  );
}

export function OnOrderList({ items }: { items: OnOrderItem[] }) {
  return (
    <Card aria-label="On order">
      <CardHeader title="On order" subtitle="Decided purchases not received yet. Spares and Lifecycle show these too." />
      {items.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">Nothing on order for this line.</p> : (
        <ul className="divide-y divide-line">
          {items.map((o) => (
            <li key={o.decision_id} className="px-4 py-2.5 text-sm">
              <div className="flex flex-wrap items-baseline gap-x-2">
                <span className="font-mono text-ink">{o.catalog_number}</span>
                <span className="tabular-nums text-ink">× {o.quantity}</span>
                {o.condition && <Badge>{o.condition}</Badge>}
              </div>
              <p className="text-xs text-ink-muted">
                {o.supplier_name}{o.expected_on ? ` · expected ${o.expected_on}` : ""} · <Link href={o.href} className="underline underline-offset-2 hover:text-ink">{o.rfq_title}</Link>
              </p>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export function LineSourcingPanel({ lineId }: { lineId: string }) {
  const { data, error } = useLoad(() => getLineSourcing(lineId), [lineId]);
  if (error != null) return <ErrorNotice error={error} />;
  if (!data) return <SkeletonRows rows={4} label="Loading sourcing for this line" />;
  const open = data.counts.draft + data.counts.sent + data.counts.quoting;
  const items = [...data.items].reverse();          // newest first
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Stat label="Open RFQs" value={open} />
        <Stat label="Waiting on quotes" value={data.counts.sent} />
        <Stat label="Quotes to compare" value={data.counts.quoting} tone={data.counts.quoting > 0 ? "accent" : undefined} />
        <Stat label="Parts on order" value={data.on_order.length} />
      </div>
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_24rem]">
        <div className="min-w-0">
          {items.length === 0 ? (
            <EmptyState title="No requests for quote on this line yet"
              body="When a part is end-of-life or not on the shelf, use Get quotes on the part (Spares, Lifecycle, a device) or start one here."
              action={<ButtonLink variant="primary" href={getQuotesHref({ catalog: "", line: lineId })}>New request for quote</ButtonLink>} />
          ) : (
            <Card aria-label="Requests for quote"><ul className="divide-y divide-line">{items.map((r) => <RfqRow key={r.id} r={r} />)}</ul></Card>
          )}
        </div>
        <OnOrderList items={data.on_order} />
      </div>
    </div>
  );
}

/** The plant view: a roll-up of its lines, each linking to that line's sourcing. */
export function PlantRollup({ plantId }: { plantId: string }) {
  const { data, error } = useLoad(() => getPlantSourcing(plantId), [plantId]);
  if (error != null) return <ErrorNotice error={error} />;
  if (!data) return <SkeletonRows rows={3} label="Loading the plant roll-up" />;
  if (data.lines.length === 0) return <EmptyState title="No lines in this plant" body="Add lines on the plant page first." />;
  return (
    <Card aria-label="Sourcing by line">
      <CardHeader title="By line" subtitle="The plant view adds up its lines. Open a line to work on its requests." />
      <ul className="divide-y divide-line">
        {data.lines.map((l) => {
          const open = l.counts.draft + l.counts.sent + l.counts.quoting;
          return (
            <li key={l.line_id}>
              <Link href={sourcingHref(l.line_id)} className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 hover:bg-surface-sunken focus:outline-none focus:ring-2 focus:ring-inset focus:ring-accent">
                <span className="text-sm font-medium text-ink">{l.line_name}</span>
                <span className="flex flex-wrap gap-1.5 text-xs">
                  <Badge tone={open ? "accent" : "neutral"}>{open} open</Badge>
                  <Badge tone={l.counts.quoting ? "accent" : "neutral"}>{l.counts.quoting} to compare</Badge>
                  <Badge tone={l.on_order ? "info" : "neutral"}>{l.on_order} on order</Badge>
                </span>
              </Link>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}
