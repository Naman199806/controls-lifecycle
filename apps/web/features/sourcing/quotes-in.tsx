"use client";
/** Quotes in: paste (or open a .txt / .eml file of) a supplier's reply; the AI reads it into fields with the quoted
 *  words, saved as "extracted" for the buyer to confirm. Or type a quote by hand (phone, portal). */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, Field, Input, Select } from "@/components/ui/primitives";
import { addQuote, extractQuotes } from "./api";
import { CONDITIONS, CONDITION_LABEL, FIELD_LABEL } from "./logic";
import type { Condition, ExtractResult, QuoteFields, Rfq } from "./types";

const MAX_FILE = 200_000;
const EMPTY: QuoteFields = { catalog_number: null, condition: null, unit_price: null, currency: null, quantity_available: null,
  lead_time_days: null, warranty_months: null, traceable: null, valid_until: null };

export function QuotesIn({ rfq, onChanged, preset }: { rfq: Rfq; onChanged: () => void; preset?: { supplier_id: string; text: string } | null }) {
  const [supplier, setSupplier] = useState(preset?.supplier_id ?? rfq.recipients[0]?.supplier_id ?? "");
  const [text, setText] = useState(preset?.text ?? "");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ExtractResult | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [manual, setManual] = useState(false);

  async function readFile(f: File | undefined) {
    if (!f) return;
    if (f.size > MAX_FILE) { setError(new Error("That file is too large to paste. Copy the reply's text instead.")); return; }
    setText(await f.text());
  }
  async function read() {
    setBusy(true); setError(null); setResult(null);
    try { setResult(await extractQuotes(rfq.id, supplier, text)); onChanged(); } catch (e) { setError(e); }
    setBusy(false);
  }

  return (
    <Card aria-label="Quotes in">
      <CardHeader title="Quotes in" subtitle="Paste a supplier's reply. The AI copies price, lead time, condition and warranty with the exact words; you confirm each quote."
        actions={<Button size="sm" variant="ghost" onClick={() => setManual((v) => !v)}>{manual ? "Paste a reply instead" : "Type a quote instead"}</Button>} />
      <div className="space-y-3 px-4 py-3">
        <Field label="From supplier">
          <Select value={supplier} onChange={(e) => setSupplier(e.target.value)}>
            {rfq.recipients.map((r) => <option key={r.supplier_id} value={r.supplier_id}>{r.supplier_name}</option>)}
          </Select>
        </Field>
        {manual ? <ManualQuote rfq={rfq} supplierId={supplier} onSaved={() => { setManual(false); onChanged(); }} /> : (
          <>
            <div>
              <label htmlFor="reply-text" className="mb-1 block text-xs font-medium text-ink-muted">The supplier&apos;s reply</label>
              <textarea id="reply-text" rows={7} value={text} onChange={(e) => setText(e.target.value)} maxLength={60000}
                placeholder="Paste the e-mail text here"
                className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-accent" />
              <label className="mt-1 inline-flex items-center gap-2 text-xs text-ink-muted">
                Or open a text or e-mail file
                <input type="file" accept=".txt,.eml,text/plain,message/rfc822" className="text-xs" onChange={(e) => void readFile(e.target.files?.[0])} />
              </label>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button variant="primary" disabled={busy || !text.trim() || !supplier} onClick={() => void read()}>{busy ? "Reading the reply" : "Read the reply"}</Button>
              <span className="text-xs text-ink-muted">Nothing counts until you confirm it.</span>
            </div>
          </>
        )}
        {error != null && <ErrorNotice error={error} />}
        {result && <ExtractSummary r={result} />}
      </div>
    </Card>
  );
}

function ExtractSummary({ r }: { r: ExtractResult }) {
  return (
    <div role="status" className="space-y-1 rounded-md border border-line bg-surface-sunken px-3 py-2 text-sm">
      <p className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-medium text-info">{r.label}</span>
        {r.ai_status === "ok" ? <span>{r.quotes.length} quote{r.quotes.length === 1 ? "" : "s"} read: confirm each below.</span> : <span>{r.message}</span>}
      </p>
      {r.ai_status === "ok" && r.message && <p className="text-xs text-ink-muted">{r.message}</p>}
      {r.unmatched > 0 && <p className="text-xs text-ink-muted">{r.unmatched} quoted part{r.unmatched === 1 ? " matches" : "s match"} no part on this request and {r.unmatched === 1 ? "was" : "were"} not saved.</p>}
      {r.dropped.length > 0 && (
        <details className="text-xs text-ink-muted">
          <summary className="cursor-pointer">{r.dropped.length} value{r.dropped.length === 1 ? "" : "s"} left out because the reply does not say {r.dropped.length === 1 ? "it" : "them"}</summary>
          <ul className="mt-1 list-disc pl-5">{r.dropped.map((d, i) => <li key={i}>{FIELD_LABEL[d.field as keyof QuoteFields] ?? d.field} “{d.value}”: {d.reason}</li>)}</ul>
        </details>
      )}
      {r.truncated && <p className="text-xs text-ink-muted">The reply was long; only the first part was read.</p>}
    </div>
  );
}

export function QuoteFieldInputs({ v, onChange, cited }: { v: QuoteFields; onChange: (v: QuoteFields) => void; cited?: Record<string, { quote: string }> }) {
  const set = (k: keyof QuoteFields, x: unknown) => onChange({ ...v, [k]: x === "" ? null : x } as QuoteFields);
  const quote = (k: string) => cited?.[k]?.quote
    ? <span className="block text-xs text-ink-muted">Reply says: <q className="text-ink">{cited[k].quote}</q></span>
    : cited ? <span className="block text-xs text-ink-faint">Not in the reply</span> : null;
  return (
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
      <Field label={FIELD_LABEL.catalog_number}><Input className="font-mono" value={v.catalog_number ?? ""} onChange={(e) => set("catalog_number", e.target.value)} />{quote("catalog_number")}</Field>
      <Field label={FIELD_LABEL.condition}>
        <Select value={v.condition ?? ""} onChange={(e) => set("condition", e.target.value as Condition)}>
          <option value="">Not stated</option>
          {CONDITIONS.map((c) => <option key={c} value={c}>{CONDITION_LABEL[c]}</option>)}
        </Select>{quote("condition")}
      </Field>
      <Field label={FIELD_LABEL.unit_price}><Input inputMode="decimal" value={v.unit_price ?? ""} onChange={(e) => set("unit_price", e.target.value)} />{quote("unit_price")}</Field>
      <Field label={FIELD_LABEL.currency}><Input maxLength={3} value={v.currency ?? ""} onChange={(e) => set("currency", e.target.value.toUpperCase())} />{quote("currency")}</Field>
      <Field label={FIELD_LABEL.quantity_available}><Input type="number" min={0} value={v.quantity_available ?? ""} onChange={(e) => set("quantity_available", e.target.value === "" ? null : Number(e.target.value))} />{quote("quantity_available")}</Field>
      <Field label={FIELD_LABEL.lead_time_days}><Input type="number" min={0} value={v.lead_time_days ?? ""} onChange={(e) => set("lead_time_days", e.target.value === "" ? null : Number(e.target.value))} />{quote("lead_time_days")}</Field>
      <Field label={FIELD_LABEL.warranty_months}><Input type="number" min={0} value={v.warranty_months ?? ""} onChange={(e) => set("warranty_months", e.target.value === "" ? null : Number(e.target.value))} />{quote("warranty_months")}</Field>
      <Field label={FIELD_LABEL.traceable}>
        <Select value={v.traceable == null ? "" : v.traceable ? "yes" : "no"} onChange={(e) => set("traceable", e.target.value === "" ? null : e.target.value === "yes")}>
          <option value="">Not stated</option><option value="yes">Yes: certificate of conformance</option><option value="no">No</option>
        </Select>{quote("traceable")}
      </Field>
      <Field label={FIELD_LABEL.valid_until}><Input type="date" value={v.valid_until ?? ""} onChange={(e) => set("valid_until", e.target.value)} />{quote("valid_until")}</Field>
    </div>
  );
}

function ManualQuote({ rfq, supplierId, onSaved }: { rfq: Rfq; supplierId: string; onSaved: () => void }) {
  const [line, setLine] = useState(rfq.lines[0]?.id ?? "");
  const [v, setV] = useState<QuoteFields>({ ...EMPTY, currency: rfq.currency, catalog_number: rfq.lines[0]?.catalog_number ?? null });
  const [error, setError] = useState<unknown>(null);
  async function save() {
    setError(null);
    try { await addQuote(rfq.id, { ...v, rfq_line_id: line, supplier_id: supplierId }); onSaved(); } catch (e) { setError(e); }
  }
  return (
    <div className="space-y-3">
      <Field label="For part">
        <Select value={line} onChange={(e) => { setLine(e.target.value); setV({ ...v, catalog_number: rfq.lines.find((l) => l.id === e.target.value)?.catalog_number ?? null }); }}>
          {rfq.lines.map((l) => <option key={l.id} value={l.id}>{l.catalog_number} × {l.quantity}</option>)}
        </Select>
      </Field>
      <QuoteFieldInputs v={v} onChange={setV} />
      {error != null && <ErrorNotice error={error} />}
      <Button variant="primary" onClick={() => void save()}>Save quote</Button>
    </div>
  );
}
