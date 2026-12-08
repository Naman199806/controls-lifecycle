"use client";
/** New request for quote: one line, the parts (quantity, need-by, allowed conditions, safety part) and the suppliers. */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, Select, cx } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { createRfq, listSuppliers } from "./api";
import { LinePicker, useLineContext } from "./line-picker";
import {
  CONDITIONS, CONDITION_LABEL, KIND_LABEL, NO_ORDERS, emptyLine, rfqHref, rfqLineFromPrefill, splitLines, validateRfq,
  type RfqPrefill,
} from "./logic";
import type { Condition, RfqCreate, RfqLineIn } from "./types";

const CURRENCIES = ["USD", "EUR", "GBP", "CAD", "MXN"];
const today = () => new Date().toISOString().slice(0, 10);

function PartRow({ line, index, onChange, onRemove }: { line: RfqLineIn; index: number; onChange: (l: RfqLineIn) => void; onRemove?: () => void }) {
  const id = `part-${index}`;
  const toggle = (c: Condition) => onChange({ ...line, conditions_allowed: line.conditions_allowed.includes(c)
    ? line.conditions_allowed.filter((x) => x !== c) : [...line.conditions_allowed, c] });
  return (
    <li className="space-y-3 px-4 py-3" aria-label={`Part ${index + 1}`}>
      <div className="grid gap-3 sm:grid-cols-[minmax(0,1.4fr)_minmax(0,1.2fr)_6rem_10rem]">
        <Field label="Catalog number">
          <Input id={`${id}-cat`} className="font-mono" value={line.catalog_number} placeholder="1756-L61/B"
            onChange={(e) => onChange({ ...line, catalog_number: e.target.value })} />
        </Field>
        <Field label="Manufacturer">
          <Input value={line.manufacturer ?? ""} placeholder="Rockwell Automation" onChange={(e) => onChange({ ...line, manufacturer: e.target.value || null })} />
        </Field>
        <Field label="Quantity">
          <Input type="number" min={1} max={100000} inputMode="numeric" value={line.quantity}
            onChange={(e) => onChange({ ...line, quantity: Number(e.target.value) })} />
        </Field>
        <Field label="Need by">
          <Input type="date" value={line.need_by ?? ""} onChange={(e) => onChange({ ...line, need_by: e.target.value || null })} />
        </Field>
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <fieldset className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <legend className="mr-2 text-xs font-medium text-ink-muted">Conditions accepted</legend>
          {CONDITIONS.map((c) => (
            <label key={c} className="inline-flex h-10 items-center gap-1.5 text-sm md:h-8">
              <input type="checkbox" className="size-4 accent-accent" checked={line.conditions_allowed.includes(c)} onChange={() => toggle(c)} />
              {CONDITION_LABEL[c]}
            </label>
          ))}
        </fieldset>
        <label className="inline-flex h-10 items-center gap-1.5 text-sm md:h-8">
          <input type="checkbox" className="size-4 accent-accent" checked={line.safety_part}
            onChange={(e) => onChange({ ...line, safety_part: e.target.checked })} />
          Safety part
        </label>
        {onRemove && <Button size="sm" variant="ghost" onClick={onRemove} aria-label={`Remove part ${index + 1}`}>Remove</Button>}
      </div>
      {line.safety_part && (
        <p className="text-xs text-ink-muted">Safety parts: a quote from a supplier that is not an authorized distributor and gives no traceability, or one with no warranty, cannot be chosen.</p>
      )}
    </li>
  );
}

export function NewRfqForm({ prefill }: { prefill: RfqPrefill }) {
  const router = useRouter();
  const [lineId, setLineId] = useState<string | null>(prefill.line);
  const ctx = useLineContext(lineId);
  const sups = useLoad(() => listSuppliers(true), []);
  const [title, setTitle] = useState("");
  const [lines, setLines] = useState<RfqLineIn[]>(() => [prefill.catalog ? rfqLineFromPrefill(prefill, today()) : emptyLine(today())]);
  const [picked, setPicked] = useState<string[]>([]);
  const [currency, setCurrency] = useState("USD");
  const [note, setNote] = useState("");
  const [paste, setPaste] = useState("");
  const [problems, setProblems] = useState<string[]>([]);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  function addPasted() {
    const got = splitLines(paste).map((p) => ({ ...emptyLine(today()), catalog_number: p.catalog, quantity: p.qty }));
    if (!got.length) return;
    setLines((ls) => [...ls.filter((l) => l.catalog_number.trim()), ...got].slice(0, 50));
    setPaste("");
  }

  async function submit() {
    const body: RfqCreate = {
      line_id: lineId ?? "", machine_id: lineId === prefill.line ? prefill.machine : null, title: title.trim() || null, currency,
      note: note.trim() || null, source: prefill.from, source_ref: prefill.catalog, supplier_ids: picked,
      lines: lines.map((l) => ({ ...l, catalog_number: l.catalog_number.trim() })),
    };
    const p = validateRfq(body);
    setProblems(p);
    if (p.length) return;
    setBusy(true);
    setError(null);
    try {
      const r = await createRfq(body);
      router.push(rfqHref(r.id));
    } catch (e) { setError(e); setBusy(false); }
  }

  return (
    <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); void submit(); }} noValidate>
      <Card>
        <CardHeader title="Line" subtitle="Every request belongs to one line; the plant view adds the lines up." />
        <div className="px-4 py-3">
          <LinePicker plants={ctx.plants} plantId={ctx.plantId} lines={ctx.lines} lineId={lineId} allowNone={false}
            onPlant={(id) => { ctx.setPlantId(id); setLineId(null); }} onLine={setLineId} />
          {ctx.error != null && <ErrorNotice error={ctx.error} />}
          <div className="mt-3 md:max-w-xl">
            <Field label="Title" hint="Optional. Defaults to the first catalog number.">
              <Input value={title} maxLength={300} onChange={(e) => setTitle(e.target.value)} placeholder="Spare CPU for the filler" />
            </Field>
          </div>
        </div>
      </Card>

      <Card>
        <CardHeader title="Parts" subtitle={prefill.from ? `Opened from ${prefill.from.replace("_", " ")}.` : undefined}
          actions={<Button size="sm" onClick={() => setLines((ls) => [...ls, emptyLine(today())].slice(0, 50))}>Add part</Button>} />
        <ul className="divide-y divide-line">
          {lines.map((l, i) => (
            <PartRow key={i} line={l} index={i} onChange={(n) => setLines((ls) => ls.map((x, j) => (j === i ? n : x)))}
              onRemove={lines.length > 1 ? () => setLines((ls) => ls.filter((_, j) => j !== i)) : undefined} />
          ))}
        </ul>
        <details className="border-t border-line px-4 py-3">
          <summary className="cursor-pointer text-sm text-ink-muted">Paste a list of parts</summary>
          <div className="mt-2 flex flex-col gap-2 sm:flex-row">
            <label htmlFor="paste-parts" className="sr-only">One part per line, quantity optional</label>
            <textarea id="paste-parts" rows={3} value={paste} onChange={(e) => setPaste(e.target.value)} placeholder={"1756-L61/B x2\n440R-S12R2"}
              className="min-h-20 w-full rounded-md border border-line-strong bg-surface px-3 py-2 font-mono text-sm text-ink focus:outline-none focus:ring-2 focus:ring-accent" />
            <Button onClick={addPasted} className="sm:self-start">Add these parts</Button>
          </div>
        </details>
      </Card>

      <Card>
        <CardHeader title="Suppliers" subtitle="From your own list. Each gets the same request; you send it from your own mail."
          actions={<Link href="/sourcing/suppliers" className="text-sm text-ink-muted underline underline-offset-2 hover:text-ink">Manage suppliers</Link>} />
        {sups.error != null ? <div className="p-4"><ErrorNotice error={sups.error} /></div>
          : !sups.data ? <div className="p-4"><SkeletonRows rows={3} label="Loading suppliers" /></div>
            : sups.data.length === 0 ? (
              <div className="p-4"><EmptyState title="No suppliers yet" body="Add the distributors, refurbishers and surplus dealers you buy from."
                action={<Link href="/sourcing/suppliers" className="text-sm underline">Add a supplier</Link>} /></div>
            ) : (
              <ul className="divide-y divide-line">
                {sups.data.map((s) => {
                  const on = picked.includes(s.id);
                  return (
                    <li key={s.id}>
                      <label className={cx("flex cursor-pointer flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3", on && "bg-accent-soft")}>
                        <input type="checkbox" className="size-4 accent-accent" checked={on}
                          onChange={() => setPicked((p) => (on ? p.filter((x) => x !== s.id) : [...p, s.id]))} />
                        <span className="text-sm font-medium text-ink">{s.name}</span>
                        <Badge tone={s.kind === "authorized" ? "success" : "neutral"}>{KIND_LABEL[s.kind]}</Badge>
                        {s.kind === "authorized" && s.authorized_for.length > 0 && <span className="text-xs text-ink-muted">for {s.authorized_for.join(", ")}</span>}
                        <span className="text-xs text-ink-muted">sells {s.conditions.join(", ")}</span>
                        <span className="text-xs text-ink-faint">{s.email ?? "no e-mail: you copy the text"}</span>
                      </label>
                    </li>
                  );
                })}
              </ul>
            )}
      </Card>

      <Card className="px-4 py-3">
        <div className="grid gap-3 sm:grid-cols-[10rem_minmax(0,1fr)]">
          <Field label="Currency">
            <Select value={currency} onChange={(e) => setCurrency(e.target.value)}>{CURRENCIES.map((c) => <option key={c}>{c}</option>)}</Select>
          </Field>
          <Field label="Note to suppliers" hint="Optional, added to every request.">
            <Input value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} placeholder="Ship to Akron Assembly, dock 3" />
          </Field>
        </div>
      </Card>

      {problems.length > 0 && (
        <div role="alert" className="rounded-md border border-danger bg-danger-soft px-3 py-2 text-sm text-danger">
          <ul className="list-disc pl-5">{problems.map((p) => <li key={p}>{p}</li>)}</ul>
        </div>
      )}
      {error != null && <ErrorNotice error={error} />}
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" variant="primary" disabled={busy}>{busy ? "Creating" : "Create request for quote"}</Button>
        <p className="text-xs text-ink-muted">{NO_ORDERS}</p>
      </div>
    </form>
  );
}
