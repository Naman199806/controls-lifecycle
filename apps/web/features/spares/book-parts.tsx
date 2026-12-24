"use client";
import { useRef, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, Select, Skeleton } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { bookApi } from "./book-api";
import { Problem, useAction } from "./book-ui";
import type { ImportResult, WhereUsed } from "./book-types";
import { Needs } from "@/features/write-access/needs";

/** The parts each machine uses: add by hand, import a CSV, mark critical, and see where a part is used. */
export function PartsPanel({ plantId }: { plantId: string }) {
  const lines = useLoad(() => bookApi.lines(plantId), [plantId]);
  const [lineSel, setLineSel] = useState<string | null>(null);
  const lineId = lineSel && lines.data?.some((l) => l.id === lineSel) ? lineSel : lines.data?.[0]?.id ?? null;
  const machines = useLoad(() => (lineId ? bookApi.machines(lineId) : Promise.resolve([])), [lineId]);
  const [machSel, setMachSel] = useState<string | null>(null);
  const machineId = machSel && machines.data?.some((m) => m.id === machSel) ? machSel : machines.data?.[0]?.id ?? null;
  const parts = useLoad(() => (machineId ? bookApi.parts(machineId) : Promise.resolve([])), [machineId]);
  const act = useAction(() => parts.reload());
  const [form, setForm] = useState({ catalog_number: "", vendor: "", qty: "1", critical: false });
  const [imp, setImp] = useState<ImportResult | null>(null);
  const [used, setUsed] = useState<{ catalog: string; rows: WhereUsed[] } | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const error = lines.error ?? machines.error ?? parts.error;

  return (
    <Card aria-labelledby="parts-title">
      <CardHeader title={<span id="parts-title">Parts lists</span>} subtitle="The parts each machine uses, how many, and which ones are critical." />
      <div className="space-y-4 px-4 py-4">
        <div className="grid gap-3 sm:max-w-xl sm:grid-cols-2">
          <Field label="Line">
            <Select value={lineId ?? ""} disabled={!lines.data?.length} onChange={(e) => { setLineSel(e.target.value); setMachSel(null); }}>
              {lines.data?.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
            </Select>
          </Field>
          <Field label="Machine">
            <Select value={machineId ?? ""} disabled={!machines.data?.length} onChange={(e) => setMachSel(e.target.value)}>
              {machines.data?.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
            </Select>
          </Field>
        </div>
        {error != null ? <ErrorNotice error={error} />
          : lines.data?.length === 0 ? <EmptyState title="No lines in this plant yet" body="Add a line and its machines first." />
          : !machineId ? (machines.data ? <EmptyState title="No machines on this line yet" /> : <Skeleton className="h-24" />)
          : (
            <>
              <Needs action="plant_settings.spares" block>
              <form className="grid gap-3 sm:grid-cols-[2fr_2fr_5rem_auto_auto] sm:items-end" onSubmit={async (e) => {
                e.preventDefault();
                const ok = await act.run(() => bookApi.addPart(machineId, {
                  catalog_number: form.catalog_number, vendor: form.vendor, qty_installed: Number(form.qty), critical: form.critical,
                }));
                if (ok) setForm({ catalog_number: "", vendor: "", qty: "1", critical: false });
              }}>
                <Field label="Catalog number"><Input value={form.catalog_number} onChange={(e) => setForm({ ...form, catalog_number: e.target.value })} placeholder="1756-L61/B" required maxLength={100} /></Field>
                <Field label="Vendor"><Input value={form.vendor} onChange={(e) => setForm({ ...form, vendor: e.target.value })} placeholder="Rockwell Automation" maxLength={120} /></Field>
                <Field label="Qty"><Input type="number" min={1} value={form.qty} onChange={(e) => setForm({ ...form, qty: e.target.value })} required /></Field>
                <label className="flex h-10 items-center gap-2 text-sm md:h-9">
                  <input type="checkbox" checked={form.critical} onChange={(e) => setForm({ ...form, critical: e.target.checked })} /> Critical
                </label>
                <Button type="submit" variant="primary" disabled={act.busy}>Add part</Button>
              </form>
              <div className="flex flex-wrap items-center gap-2">
                <input ref={file} type="file" accept=".csv,text/csv" className="sr-only" aria-label="Parts list CSV" onChange={async (e) => {
                  const f = e.target.files?.[0];
                  if (!f) return;
                  const r = await act.run(() => bookApi.importParts(machineId, f));
                  if (r) setImp(r);
                  e.target.value = "";
                }} />
                <Button size="sm" onClick={() => file.current?.click()}>Import parts from CSV</Button>
                <span className="text-xs text-ink-muted">Columns: part number, vendor, qty, critical (yes/no).</span>
              </div>
              </Needs>
              <Problem text={act.error} />
              {imp && (
                <p role="status" className="text-sm text-ink-muted">
                  Imported {imp.written} part{imp.written === 1 ? "" : "s"}.
                  {imp.rejected.length > 0 && ` ${imp.rejected.length} row${imp.rejected.length === 1 ? "" : "s"} skipped: ${imp.rejected.map((r) => `row ${r.row} (${r.reason})`).join("; ")}.`}
                </p>
              )}

              {!parts.data ? <Skeleton className="h-24" /> : parts.data.length === 0 ? (
                <EmptyState title="No parts listed for this machine yet" body="Add the parts it uses above, or import a CSV." />
              ) : (
                <ul className="divide-y divide-line rounded-lg border border-line" aria-label="Parts on this machine">
                  {parts.data.map((p) => (
                    <li key={p.id} data-testid="part-row" className="flex flex-wrap items-center gap-x-4 gap-y-2 px-3 py-3">
                      <div className="min-w-0 flex-1">
                        <div className="font-mono text-sm font-semibold text-ink">{p.catalog_number}</div>
                        <div className="text-xs text-ink-muted">{p.vendor || "Vendor not given"}{p.description ? ` · ${p.description}` : ""}</div>
                      </div>
                      {p.source === "recommendation" && <Badge tone="info">From a recommendation</Badge>}
                      <Needs action="plant_settings.spares">
                      <label className="flex items-center gap-1.5 text-sm">
                        <input type="checkbox" checked={p.critical} disabled={act.busy} aria-label={`${p.catalog_number} critical`}
                          onChange={(e) => act.run(() => bookApi.updatePart(p.id, { critical: e.target.checked }))} /> Critical
                      </label>
                      <label className="flex items-center gap-1.5 text-xs text-ink-muted">Qty
                        <Input className="!h-8 !w-16 md:!h-8" type="number" min={1} defaultValue={p.qty_installed} aria-label={`${p.catalog_number} quantity`}
                          onBlur={(e) => {
                            const n = Number(e.target.value);
                            if (n >= 1 && n !== p.qty_installed) act.run(() => bookApi.updatePart(p.id, { qty_installed: n }));
                          }} />
                      </label>
                      </Needs>
                      <Button size="sm" variant="ghost" onClick={async () => setUsed({ catalog: p.catalog_number, rows: await bookApi.whereUsed(plantId, p.catalog_number) })}>Where used</Button>
                      <Needs action="plant_settings.spares">
                        <Button size="sm" variant="ghost" disabled={act.busy} aria-label={`Remove ${p.catalog_number}`} onClick={() => act.run(() => bookApi.removePart(p.id))}>Remove</Button>
                      </Needs>
                    </li>
                  ))}
                </ul>
              )}
              {used && (
                <div data-testid="where-used" className="rounded-lg border border-line bg-surface-sunken px-3 py-3">
                  <h3 className="text-sm font-semibold text-ink">Where {used.catalog} is used</h3>
                  <ul className="mt-1 space-y-0.5 text-sm text-ink-muted">
                    {used.rows.map((u) => <li key={u.machine_id}>{u.line_name} · {u.machine_name} · {u.qty_installed} installed{u.critical ? " · critical" : ""}</li>)}
                  </ul>
                  <Button size="sm" variant="ghost" className="mt-2" onClick={() => setUsed(null)}>Close</Button>
                </div>
              )}
            </>
          )}
      </div>
    </Card>
  );
}
