"use client";
import { useState } from "react";
import { Button, Field, Input, Select } from "@/components/ui/primitives";
import { updateInputs } from "./api";
import { fromForm, toForm, type InputsForm } from "./logic";
import type { Proposal } from "./types";

function Pair({ label, unit, low, high, onLow, onHigh, hint }: { label: string; unit?: string; low: string; high: string;
  onLow: (v: string) => void; onHigh: (v: string) => void; hint?: string }) {
  const id = label.toLowerCase().replace(/[^a-z]+/g, "-");
  return (
    <fieldset className="min-w-0">
      <legend className="mb-1 text-xs font-medium text-ink-muted">{label}{unit ? ` (${unit})` : ""}</legend>
      <div className="flex items-center gap-2">
        <label className="sr-only" htmlFor={`${id}-low`}>{label} low</label>
        <Input id={`${id}-low`} inputMode="decimal" className="h-10 w-full tabular-nums" placeholder="Low" value={low} onChange={(e) => onLow(e.target.value)} />
        <span className="text-ink-faint" aria-hidden>–</span>
        <label className="sr-only" htmlFor={`${id}-high`}>{label} high</label>
        <Input id={`${id}-high`} inputMode="decimal" className="h-10 w-full tabular-nums" placeholder="High" value={high} onChange={(e) => onHigh(e.target.value)} />
      </div>
      {hint && <p className="mt-1 text-xs text-ink-faint">{hint}</p>}
    </fieldset>
  );
}

/** Every payback input, editable. Saving sends them to the API, where rules.payback recalculates. */
export function InputsEditor({ proposal, onSaved, onCancel }: { proposal: Proposal; onSaved: (p: Proposal) => void; onCancel: () => void }) {
  const [f, setF] = useState<InputsForm>(() => toForm(proposal.inputs));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof InputsForm) => (v: string) => setF((x) => ({ ...x, [k]: v }));

  async function save() {
    setError(null);
    let inputs;
    try { inputs = fromForm(f, proposal.inputs); } catch (e) { setError((e as Error).message); return; }
    setBusy(true);
    try { onSaved(await updateInputs(proposal.id, inputs)); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  return (
    <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); void save(); }}>
      <p className="text-xs text-ink-muted">
        Low and high for estimates; one value when you know it. The loss per week ({proposal.inputs.loss_minutes_per_week} min) comes from the MES data.
      </p>
      <div className="grid gap-4 sm:grid-cols-2">
        <Pair label="Parts cost" low={f.partsLow} high={f.partsHigh} onLow={set("partsLow")} onHigh={set("partsHigh")} hint="From a quote or the storeroom price" />
        <Pair label="Labour to install" unit="hours" low={f.labourLow} high={f.labourHigh} onLow={set("labourLow")} onHigh={set("labourHigh")}
          hint={proposal.origin === "ai" ? "Pre-filled hours are an AI estimate: edit them" : undefined} />
        <Field label="Labour rate per hour">
          <Input inputMode="decimal" className="h-10 tabular-nums" value={f.labourRate} onChange={(e) => set("labourRate")(e.target.value)} />
        </Field>
        <Pair label="Downtime to install" unit="minutes" low={f.downtimeLow} high={f.downtimeHigh} onLow={set("downtimeLow")} onHigh={set("downtimeHigh")} />
        <Pair label="Expected reduction of the loss" unit="%" low={f.reductionLow} high={f.reductionHigh} onLow={set("reductionLow")} onHigh={set("reductionHigh")}
          hint="Default for this kind of option: edit to your estimate" />
        <Pair label="Labour hours freed per week" low={f.freedLow} high={f.freedHigh} onLow={set("freedLow")} onHigh={set("freedHigh")} />
        <Pair label="Recurring cost per year" low={f.recurringLow} high={f.recurringHigh} onLow={set("recurringLow")} onHigh={set("recurringHigh")} hint="Maintenance, consumables, extra checks" />
        <Field label="Weeks of production per year">
          <Input inputMode="decimal" className="h-10 tabular-nums" value={f.weeks} onChange={(e) => set("weeks")(e.target.value)} />
        </Field>
      </div>
      <div className="grid gap-4 rounded-md border border-line bg-surface-sunken px-3 py-3 sm:grid-cols-2">
        <Field label="Value of a recovered minute">
          <Select className="h-10" value={f.valueMethod} onChange={(e) => set("valueMethod")(e.target.value)}>
            <option value="margin">Margin per unit x units per minute</option>
            <option value="flat">Flat rate per minute</option>
            <option value="none">Not entered yet</option>
          </Select>
        </Field>
        {f.valueMethod === "margin" && (
          <div className="grid grid-cols-2 gap-2">
            <Field label="Margin per unit"><Input inputMode="decimal" className="h-10 tabular-nums" value={f.margin} onChange={(e) => set("margin")(e.target.value)} /></Field>
            <Field label="Units per minute"><Input inputMode="decimal" className="h-10 tabular-nums" value={f.units} onChange={(e) => set("units")(e.target.value)} /></Field>
          </div>
        )}
        {f.valueMethod === "flat" && (
          <Field label="Value per minute"><Input inputMode="decimal" className="h-10 tabular-nums" value={f.rate} onChange={(e) => set("rate")(e.target.value)} /></Field>
        )}
        {f.valueMethod !== "none" && (
          <div className="sm:col-span-2">
            <Field label="Where the value comes from (optional)">
              <Input className="h-10" value={f.valueNote} onChange={(e) => set("valueNote")(e.target.value)} placeholder="Finance FY26 margin" />
            </Field>
          </div>
        )}
      </div>
      {error && <p role="alert" className="rounded-md bg-danger-soft px-3 py-2 text-sm text-danger">{error}</p>}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" disabled={busy}>{busy ? "Recalculating…" : "Save and recalculate"}</Button>
        <Button type="button" variant="ghost" onClick={onCancel}>Cancel</Button>
      </div>
    </form>
  );
}
