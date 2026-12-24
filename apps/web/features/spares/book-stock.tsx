"use client";
import { useRef, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, Skeleton } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { bookApi } from "./book-api";
import { Problem, useAction } from "./book-ui";
import type { ImportResult, StockRow } from "./book-types";
import { Needs, useMayChange } from "@/features/write-access/needs";

const BLANK = { catalog_number: "", on_hand: "0", min_qty: "0", max_qty: "", bin: "" };
const num = (v: string) => (v.trim() === "" ? null : Number(v));

/** What the plant holds: on hand, min, max, bin. Count by hand or import the storeroom CSV. */
export function StockPanel({ plantId }: { plantId: string }) {
  const stock = useLoad(() => bookApi.stock(plantId), [plantId]);
  const act = useAction(() => stock.reload());
  const [imp, setImp] = useState<ImportResult | null>(null);
  const [form, setForm] = useState(BLANK);
  const file = useRef<HTMLInputElement>(null);
  const { allowed: mayStock } = useMayChange("plant_settings.spares");

  return (
    <Card aria-labelledby="stock-title">
      <CardHeader title={<span id="stock-title">Stock</span>}
        subtitle="Counts here are the plant's own. Racklore never writes to your CMMS or storeroom system: import its export to refresh."
        actions={(
          <Needs action="plant_settings.spares">
            <input ref={file} type="file" accept=".csv,text/csv" className="sr-only" aria-label="Stock CSV" onChange={async (e) => {
              const f = e.target.files?.[0];
              if (!f) return;
              const r = await act.run(() => bookApi.importStock(plantId, f));
              if (r) setImp(r);
              e.target.value = "";
            }} />
            <Button size="sm" onClick={() => file.current?.click()}>Import stock CSV</Button>
          </Needs>
        )} />
      <div className="space-y-4 px-4 py-4">
        <Needs action="plant_settings.spares" block>
        <form className="grid gap-3 sm:grid-cols-[2fr_5rem_5rem_5rem_1fr_auto] sm:items-end" onSubmit={async (e) => {
          e.preventDefault();
          const ok = await act.run(() => bookApi.setStock(plantId, {
            catalog_number: form.catalog_number, on_hand: num(form.on_hand), min_qty: num(form.min_qty), max_qty: num(form.max_qty), bin: form.bin || null,
          }));
          if (ok) setForm(BLANK);
        }}>
          <Field label="Catalog number"><Input value={form.catalog_number} onChange={(e) => setForm({ ...form, catalog_number: e.target.value })} required maxLength={100} /></Field>
          <Field label="On hand"><Input type="number" min={0} value={form.on_hand} onChange={(e) => setForm({ ...form, on_hand: e.target.value })} /></Field>
          <Field label="Min"><Input type="number" min={0} value={form.min_qty} onChange={(e) => setForm({ ...form, min_qty: e.target.value })} /></Field>
          <Field label="Max"><Input type="number" min={0} value={form.max_qty} onChange={(e) => setForm({ ...form, max_qty: e.target.value })} /></Field>
          <Field label="Bin"><Input value={form.bin} onChange={(e) => setForm({ ...form, bin: e.target.value })} maxLength={80} /></Field>
          <Button type="submit" variant="primary" disabled={act.busy}>Save part</Button>
        </form>
        </Needs>
        <Problem text={act.error} />
        {imp && (
          <p role="status" className="text-sm text-ink-muted">
            Imported {imp.written} row{imp.written === 1 ? "" : "s"}.
            {imp.rejected.length > 0 && ` ${imp.rejected.length} skipped: ${imp.rejected.map((r) => `row ${r.row} (${r.reason})`).join("; ")}.`}
          </p>
        )}
        {stock.error != null ? <ErrorNotice error={stock.error} />
          : !stock.data ? <Skeleton className="h-24" />
          : stock.data.length === 0 ? <EmptyState title="No stock recorded for this plant" body="Add a part above or import the storeroom CSV (part number, on hand, min, max, bin)." />
          : (
            <ul className="divide-y divide-line rounded-lg border border-line" aria-label="Stock">
              {stock.data.map((s) => (
                <StockLine key={s.id} s={s} busy={act.busy || !mayStock}
                  onCount={(n) => act.run(() => bookApi.setStock(plantId, { catalog_number: s.catalog_number, on_hand: n }))} />
              ))}
            </ul>
          )}
      </div>
    </Card>
  );
}

function StockLine({ s, busy, onCount }: { s: StockRow; busy: boolean; onCount: (n: number) => void }) {
  return (
    <li data-testid="stock-row" className="flex flex-wrap items-center gap-x-4 gap-y-2 px-3 py-3">
      <div className="min-w-0 flex-1">
        <div className="font-mono text-sm font-semibold text-ink">{s.catalog_number}</div>
        <div className="text-xs text-ink-muted">{s.description ?? "No description"} · {s.vendor || "Vendor not given"}{s.bin ? ` · Bin ${s.bin}` : " · No bin"}</div>
      </div>
      {s.low && <Badge tone="accent">Below minimum</Badge>}
      <span className="text-xs tabular-nums text-ink-muted">
        min {s.min_qty}{s.max_qty !== null ? ` · max ${s.max_qty}` : ""}{s.reserved ? ` · ${s.reserved} reserved` : ""}
      </span>
      <label className="flex items-center gap-1.5 text-xs text-ink-muted">On hand
        <Input className="!h-8 !w-20 md:!h-8" type="number" min={0} defaultValue={s.on_hand} key={`${s.id}-${s.on_hand}`} disabled={busy}
          aria-label={`${s.catalog_number} on hand`}
          onBlur={(e) => {
            const n = Number(e.target.value);
            if (Number.isInteger(n) && n >= 0 && n !== s.on_hand) onCount(n);
          }} />
      </label>
    </li>
  );
}
