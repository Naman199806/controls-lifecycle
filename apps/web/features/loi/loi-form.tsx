"use client";
/** New or edited LOI draft (brief 135). Every input is labelled; the server checks the same limits again. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, Field, Input } from "@/components/ui/primitives";
import { toLoiIn, usd, parsePrice, validateDraft } from "./logic";
import type { LoiDraft, LoiIn, LoiOptions } from "./types";

const TEXTAREA = "block w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none focus-visible:ring-2 focus-visible:ring-accent/40";

export function LoiForm({ options, initial, title, submitLabel, onSubmit, onCancel }: {
  options: LoiOptions; initial: LoiDraft; title: string; submitLabel: string;
  onSubmit: (body: LoiIn) => Promise<void>; onCancel: () => void;
}) {
  const [d, setD] = useState<LoiDraft>(initial);
  const [busy, setBusy] = useState(false);
  const [tried, setTried] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const errs = validateDraft(d, options);
  const show = (k: keyof LoiDraft) => (tried ? errs[k] : undefined);
  const set = (k: keyof LoiDraft) => (e: { target: { value: string } }) => setD({ ...d, [k]: e.target.value });
  const price = parsePrice(d.price);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setTried(true);
    if (Object.keys(errs).length) return;
    setBusy(true);
    setError(null);
    try { await onSubmit(toLoiIn(d, options)); } catch (x) { setError(x); } finally { setBusy(false); }
  }

  return (
    <Card>
      <CardHeader title={title} subtitle={`Free ${options.pilot_days}-day pilot on one line · non-binding`} />
      <form className="space-y-4 px-4 py-4" onSubmit={submit} noValidate>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="Plant" hint={show("plant_name")}><Input value={d.plant_name} onChange={set("plant_name")} placeholder="Company and plant" /></Field>
          <Field label="Line for the pilot" hint={show("line_name")}><Input value={d.line_name} onChange={set("line_name")} placeholder="For example, filler line 3" /></Field>
          <Field label="Contact name" hint={show("contact_name")}><Input value={d.contact_name} onChange={set("contact_name")} autoComplete="off" /></Field>
          <Field label="Contact title (optional)" hint={show("contact_title")}><Input value={d.contact_title} onChange={set("contact_title")} placeholder="Plant manager" /></Field>
          <Field label="Contact email" hint={show("contact_email")}><Input type="email" inputMode="email" value={d.contact_email} onChange={set("contact_email")} autoComplete="off" /></Field>
          <Field label="Pilot start" hint={show("pilot_start")}><Input type="date" value={d.pilot_start} onChange={set("pilot_start")} /></Field>
        </div>

        <fieldset>
          <legend className="mb-1 text-xs font-medium text-ink">Success criteria: give a target for the ones you agreed</legend>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {options.criteria.map((c) => (
              <label key={c.key} className="flex items-center gap-2 rounded-md border border-line px-3 py-2">
                <span className="min-w-0 flex-1 text-sm text-ink">{c.label}</span>
                <Input className="w-24 text-right tabular-nums" inputMode="decimal" aria-label={`${c.label} target (${c.unit})`}
                  value={d.criteria[c.key] ?? ""} placeholder="—"
                  onChange={(e) => setD({ ...d, criteria: { ...d.criteria, [c.key]: e.target.value } })} />
                <span className="w-12 text-xs text-ink-muted">{c.unit}</span>
              </label>
            ))}
          </div>
          {tried && errs.criteria && <p className="mt-1 text-xs text-danger">{errs.criteria}</p>}
        </fieldset>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="Price after the pilot (USD a year)"
            hint={show("price") ?? (price === options.published_price ? "The published price for one line" : `Published price is ${usd(options.published_price)}`)}>
            <Input inputMode="numeric" value={d.price} onChange={set("price")} />
          </Field>
          <Field label="Notes (only you see these)" hint={show("notes")}>
            <textarea className={TEXTAREA} rows={2} value={d.notes} onChange={set("notes")} />
          </Field>
        </div>

        {error != null && <ErrorNotice error={error} />}
        <div className="flex flex-wrap gap-2">
          <Button type="submit" variant="primary" disabled={busy}>{submitLabel}</Button>
          <Button onClick={onCancel} disabled={busy}>Cancel</Button>
        </div>
        <p className="text-xs text-ink-faint">{options.footer}</p>
      </form>
    </Card>
  );
}
