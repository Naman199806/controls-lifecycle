"use client";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, Select, Skeleton, Stat } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { listSparePlants } from "./api";
import { bookApi } from "./book-api";
import { coverageHeadline, splitReason } from "./book-logic";
import { Problem, useAction } from "./book-ui";
import { PartsPanel } from "./book-parts";
import { StockPanel } from "./book-stock";
import type { SparePlant } from "./types";

export const BOOK_TABS = [
  { id: "coverage", label: "Line coverage" },
  { id: "parts", label: "Parts lists" },
  { id: "stock", label: "Stock" },
  { id: "low", label: "Low stock" },
  { id: "reserved", label: "Reserved" },
] as const;
export type BookTab = (typeof BOOK_TABS)[number]["id"];

function PanelLoading() {
  return <div className="space-y-2" aria-busy="true">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-14" />)}</div>;
}

/** Spares for each line: coverage, parts lists, stock, low stock, reserved. Rendered under /spares?tab=... */
export function BookView({ tab, plant: plantParam, order }: { tab: BookTab; plant?: string | null; order?: string | null }) {
  const plants = useLoad(() => listSparePlants("data"), []);
  const [picked, setPicked] = useState<string | null>(plantParam ?? null);
  const plantId = picked ?? plants.data?.[0]?.id ?? null;
  return (
    <div>
      <div className="mb-4 sm:max-w-xs">
        <Field label="Plant">
          <Select id="book-plant" value={plantId ?? ""} disabled={!plants.data} onChange={(e) => setPicked(e.target.value)}>
            {!plants.data && <option value="">Loading plants…</option>}
            {plants.data?.map((p: SparePlant) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </Select>
        </Field>
      </div>
      {plants.error != null ? <ErrorNotice error={plants.error} />
        : plants.data?.length === 0 ? <EmptyState title="No plants yet" body="Add a plant and its lines first, then list the parts each machine uses." />
        : !plantId ? <Skeleton className="h-40" />
        : tab === "coverage" ? <CoveragePanel plantId={plantId} />
        : tab === "parts" ? <PartsPanel plantId={plantId} />
        : tab === "stock" ? <StockPanel plantId={plantId} />
        : tab === "low" ? <LowStockPanel plantId={plantId} />
        : <ReservedPanel plantId={plantId} initialOrder={order ?? ""} />}
    </div>
  );
}

// ---- Line coverage ----------------------------------------------------------------------------------

function CoveragePanel({ plantId }: { plantId: string }) {
  const lines = useLoad(() => bookApi.lines(plantId), [plantId]);
  const [picked, setPicked] = useState<string | null>(null);
  const lineId = picked && lines.data?.some((l) => l.id === picked) ? picked : lines.data?.[0]?.id ?? null;
  const cov = useLoad(() => (lineId ? bookApi.coverage(lineId) : new Promise<never>(() => {})), [lineId]);
  const data = cov.data && cov.data.line_id === lineId ? cov.data : null;
  const error = lines.error ?? cov.error;
  return (
    <Card aria-labelledby="cov-title">
      <CardHeader title={<span id="cov-title">Spares for each line</span>}
        subtitle="Critical parts only. A part is covered when the storeroom has it available, exact part and series." />
      <div className="space-y-4 px-4 py-4">
        <div className="sm:max-w-xs">
          <Field label="Line">
            <Select value={lineId ?? ""} disabled={!lines.data?.length} onChange={(e) => setPicked(e.target.value)}>
              {lines.data?.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
            </Select>
          </Field>
        </div>
        {error != null ? <ErrorNotice error={error} />
          : lines.data?.length === 0 ? <EmptyState title="No lines in this plant yet" body="Add a line, then list the parts its machines use." />
          : !data ? <PanelLoading />
          : (
            <>
              <div className="grid grid-cols-2 gap-3 sm:max-w-md">
                <Stat label="Covered" value={`${data.covered} of ${data.total}`} hint="critical spares" />
                <Stat label="Gaps" value={data.gaps.length} tone={data.gaps.length ? "danger" : undefined} hint="riskiest first" />
              </div>
              <p data-testid="coverage-headline" className="text-base font-semibold text-ink">{coverageHeadline(data)}</p>
              {data.total === 0 ? (
                <EmptyState title="No critical parts listed" body="Mark parts as critical on the Parts lists tab and they are counted here." />
              ) : data.gaps.length === 0 ? (
                <p className="text-sm text-ink-muted">Every critical part on this line is on the shelf.</p>
              ) : (
                <ol className="divide-y divide-line rounded-lg border border-line" aria-label="Gaps, riskiest first">
                  {data.gaps.map((g) => (
                    <li key={g.catalog_number} data-testid="gap" className="px-3 py-3">
                      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                        <span className="font-mono text-sm font-semibold text-ink">{g.catalog_number}</span>
                        <span className="text-xs text-ink-muted">{g.vendor || "Vendor not given"} · {g.machines.join(", ")}</span>
                        {g.criticality !== null && g.criticality >= 4 && <Badge tone="danger">A machine</Badge>}
                        {(g.lifecycle_status === "discontinued" || g.lifecycle_status === "end_of_life") && (
                          <Badge tone="accent">{g.lifecycle_status.replace(/_/g, " ")}</Badge>
                        )}
                        <span className="ml-auto text-xs tabular-nums text-ink-muted">{g.available} of {g.needed} needed</span>
                      </div>
                      <ul className="mt-1.5 space-y-0.5 text-xs text-ink-muted">
                        {g.reasons.map((r) => {
                          const { text, source } = splitReason(r);
                          return <li key={r}>{text}{source && <span className="text-ink-faint"> (source: {source})</span>}</li>;
                        })}
                      </ul>
                    </li>
                  ))}
                </ol>
              )}
            </>
          )}
      </div>
    </Card>
  );
}

// ---- Low stock -------------------------------------------------------------------------------------

function LowStockPanel({ plantId }: { plantId: string }) {
  const stock = useLoad(() => bookApi.stock(plantId), [plantId]);
  const plants = useLoad(() => listSparePlants("data"), []);
  const plantName = plants.data?.find((p) => p.id === plantId)?.name ?? "plant";
  const low = (stock.data ?? [])
    .filter((s) => s.low)
    .sort((a, b) => (a.available - a.min_qty) - (b.available - b.min_qty) || a.catalog_number.localeCompare(b.catalog_number));
  function download() {
    const blob = new Blob([bookApi.lowCsv(low)], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `low-stock-${plantName.replace(/[^A-Za-z0-9]+/g, "-").replace(/^-+|-+$/g, "").toLowerCase()}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  }
  return (
    <Card aria-labelledby="low-title">
      <CardHeader title={<span id="low-title">Low stock</span>}
        subtitle="Below the minimum once reserved parts are taken out. The suggestion is the quantity that reaches max."
        actions={<Button size="sm" disabled={!low.length} onClick={download}>Download CSV for purchasing</Button>} />
      <div className="px-4 py-4">
        {stock.error != null ? <ErrorNotice error={stock.error} />
          : !stock.data ? <PanelLoading />
          : low.length === 0 ? <EmptyState title="Nothing is below its minimum" body="Set a minimum on the Stock tab and parts that fall below it show up here." />
          : (
            <>
              <ul className="divide-y divide-line rounded-lg border border-line" aria-label="Parts below minimum">
                {low.map((s) => (
                  <li key={s.id} data-testid="low-row" className="flex flex-wrap items-center gap-x-4 gap-y-1 px-3 py-3">
                    <div className="min-w-0 flex-1">
                      <div className="font-mono text-sm font-semibold text-ink">{s.catalog_number}</div>
                      <div className="text-xs text-ink-muted">
                        {s.description ?? "No description"} · {s.vendor || "Vendor not given"}{s.bin ? ` · Bin ${s.bin}` : ""}
                      </div>
                    </div>
                    <div className="text-xs tabular-nums text-ink-muted">
                      {s.available} available, min {s.min_qty}{s.max_qty !== null ? `, max ${s.max_qty}` : ""}
                    </div>
                    <Badge tone="accent"><span data-testid="reorder">Order {s.reorder_qty}</span></Badge>
                  </li>
                ))}
              </ul>
              <p className="mt-3 text-xs text-ink-muted">Nothing is ordered or paid from here. The CSV is for purchasing to pick up.</p>
            </>
          )}
      </div>
    </Card>
  );
}

// ---- Reserved ---------------------------------------------------------------------------------------

function ReservedPanel({ plantId, initialOrder }: { plantId: string; initialOrder: string }) {
  const stock = useLoad(() => bookApi.stock(plantId), [plantId]);
  const open = useLoad(() => bookApi.plantReservations(plantId), [plantId]);
  const [order, setOrder] = useState(initialOrder);
  const [pickedStock, setStockId] = useState("");
  const [qty, setQty] = useState("1");
  const [note, setNote] = useState<string | null>(null);
  const act = useAction(() => { stock.reload(); open.reload(); });
  const stockId = stock.data?.some((s) => s.id === pickedStock) ? pickedStock : stock.data?.find((s) => s.available > 0)?.id ?? stock.data?.[0]?.id ?? "";
  const mine = (open.data ?? []).filter((r) => !order.trim() || r.work_order_ref === order.trim());

  return (
    <Card aria-labelledby="res-title">
      <CardHeader title={<span id="res-title">Reserve parts for a work order</span>}
        subtitle="Reserving holds parts back. When the order closes they are used up and the count drops; the history stays." />
      <div className="space-y-4 px-4 py-4">
        <form className="grid gap-3 sm:grid-cols-[1fr_2fr_6rem_auto] sm:items-end" onSubmit={async (e) => {
          e.preventDefault();
          setNote(null);
          const r = await act.run(() => bookApi.reserve(stockId, order, Number(qty)));
          if (r) setNote(`Reserved ${r.qty} of ${r.catalog_number} for ${r.work_order_ref}.`);
        }}>
          <Field label="Work order"><Input value={order} onChange={(e) => setOrder(e.target.value)} placeholder="WO-1048" maxLength={80} required /></Field>
          <Field label="Part">
            <Select value={stockId} onChange={(e) => setStockId(e.target.value)} disabled={!stock.data?.length}>
              {stock.data?.map((s) => <option key={s.id} value={s.id}>{s.catalog_number} · {s.available} available{s.bin ? ` · ${s.bin}` : ""}</option>)}
            </Select>
          </Field>
          <Field label="Quantity"><Input type="number" min={1} value={qty} onChange={(e) => setQty(e.target.value)} required /></Field>
          <Button type="submit" variant="primary" disabled={act.busy || !stockId || !order.trim()}>Reserve</Button>
        </form>
        <Problem text={act.error} />
        {note && <p role="status" className="text-sm text-ink-muted">{note}</p>}

        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-ink">{order.trim() ? `Held for ${order.trim()}` : "Held for open work orders"}</h3>
          {order.trim() && (
            <Button size="sm" disabled={act.busy || !mine.length} onClick={async () => {
              const done = await act.run(() => bookApi.closeOrder(order));
              if (done) setNote(done.length ? `Order ${order.trim()} closed: ${done.length} part${done.length === 1 ? "" : "s"} used up.` : "Nothing was held for that order.");
            }}>Close order and use up parts</Button>
          )}
        </div>
        {open.error != null ? <ErrorNotice error={open.error} />
          : !open.data ? <PanelLoading />
          : mine.length === 0 ? <p className="text-sm text-ink-muted">Nothing is reserved{order.trim() ? " for this order" : ""}.</p>
          : (
            <ul className="divide-y divide-line rounded-lg border border-line" aria-label="Reservations">
              {mine.map((r) => (
                <li key={r.id} data-testid="reservation" className="flex flex-wrap items-center gap-x-4 gap-y-1 px-3 py-3">
                  <span className="font-mono text-sm font-semibold text-ink">{r.catalog_number}</span>
                  <span className="text-xs text-ink-muted">{r.work_order_ref}{r.bin ? ` · Bin ${r.bin}` : ""}</span>
                  <span className="ml-auto text-sm tabular-nums">× {r.qty}</span>
                  <Button size="sm" disabled={act.busy} onClick={() => act.run(() => bookApi.release(r.id))}>Release</Button>
                </li>
              ))}
            </ul>
          )}
      </div>
    </Card>
  );
}
