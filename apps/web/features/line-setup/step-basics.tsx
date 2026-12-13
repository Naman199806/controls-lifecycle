"use client";
/** Step 1: line basics (brief 196). Name, product(s), shift pattern, ideal rate, planned stops. */
import { useState } from "react";
import { Button, Field, Input, Select } from "@/components/ui/primitives";
import { saveBasics } from "./api";
import { basicsBody, basicsErrors, SHIFT_PATTERNS, type BasicsForm } from "./logic";
import type { Setup } from "./types";
import { SaveState, StepFooter, useSaver } from "./wizard-bits";

const PRESET_STOPS = [{ name: "Breaks", minutes: "30" }, { name: "Changeover", minutes: "20" }];

export function formFrom(s: Setup): BasicsForm {
  const b = s.basics;
  return {
    name: s.line_name, products: (b.products ?? []).join(", "), shift_pattern: b.shift_pattern ?? "",
    ideal_rate: b.ideal_rate_per_min != null ? String(b.ideal_rate_per_min) : "",
    stops: (b.planned_stops ?? []).map((p) => ({ name: p.name, minutes: String(p.minutes_per_shift) })),
  };
}

export function BasicsStep({ setup, onSaved, goto }: { setup: Setup; onSaved: (s: Setup) => void; goto: (n: number) => void }) {
  const [f, setF] = useState<BasicsForm>(() => formFrom(setup));
  const [shown, setShown] = useState(false);
  const { save, busy, error, savedAt } = useSaver(onSaved);
  const errs = basicsErrors(f);
  const set = (p: Partial<BasicsForm>) => setF((c) => ({ ...c, ...p }));
  const setStop = (i: number, p: Partial<{ name: string; minutes: string }>) => set({ stops: f.stops.map((s, j) => (j === i ? { ...s, ...p } : s)) });
  async function next() {
    setShown(true);
    if (Object.keys(errs).length) return;
    const ok = await save(() => saveBasics(setup.line_id, basicsBody(f), 2));
    if (ok) goto(2);
  }
  const show = (k: string) => (shown ? errs[k] : undefined);
  return (
    <div className="space-y-5">
      {setup.sample && <p className="rounded-md border border-line bg-info-soft px-3 py-2 text-sm text-ink">This line was filled from the <strong>sample packaging line</strong>. Replace the sample products, machines and rate with yours.</p>}
      <div className="grid gap-4 md:grid-cols-2">
        <Field label="Line name" hint={show("name")}><Input className="h-10" value={f.name} onChange={(e) => set({ name: e.target.value })} aria-invalid={!!show("name")} /></Field>
        <Field label="Product(s)" hint="What this line makes. Separate several with commas."><Input className="h-10" value={f.products} onChange={(e) => set({ products: e.target.value })} placeholder="500 ml still water, 1 l still water" /></Field>
        <Field label="Shift pattern">
          <Select className="h-10" value={f.shift_pattern} onChange={(e) => set({ shift_pattern: e.target.value })}>
            <option value="">Choose…</option>
            {SHIFT_PATTERNS.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
          </Select>
        </Field>
        <Field label="Ideal rate (units per minute)" hint={show("ideal_rate") ?? "The fastest the line should run when nothing is wrong."}>
          <Input className="h-10" inputMode="decimal" value={f.ideal_rate} onChange={(e) => set({ ideal_rate: e.target.value })} placeholder="600" aria-invalid={!!show("ideal_rate")} />
        </Field>
      </div>
      <fieldset className="space-y-2">
        <legend className="text-sm font-semibold text-ink">Planned stops</legend>
        <p className="text-xs text-ink-muted">Time that is planned, not lost: breaks, changeovers, cleaning. Minutes per shift.</p>
        {f.stops.map((s, i) => (
          <div key={i} className="flex flex-wrap items-start gap-2">
            <Input className="h-10 min-w-40 flex-1" aria-label={`Planned stop ${i + 1} name`} value={s.name} onChange={(e) => setStop(i, { name: e.target.value })} placeholder="Breaks" />
            <Input className="h-10 w-28" inputMode="numeric" aria-label={`Planned stop ${i + 1} minutes per shift`} value={s.minutes} onChange={(e) => setStop(i, { minutes: e.target.value })} placeholder="min / shift" />
            <Button className="min-h-10" onClick={() => set({ stops: f.stops.filter((_, j) => j !== i) })} aria-label={`Remove planned stop ${i + 1}`}>Remove</Button>
            {show(`stop-${i}`) && <p className="w-full text-xs text-danger">{show(`stop-${i}`)}</p>}
          </div>
        ))}
        <div className="flex flex-wrap gap-2">
          <Button className="min-h-10" onClick={() => set({ stops: [...f.stops, { name: "", minutes: "" }] })}>Add planned stop</Button>
          {f.stops.length === 0 && <Button className="min-h-10" onClick={() => set({ stops: PRESET_STOPS })}>Use breaks and changeover</Button>}
        </div>
      </fieldset>
      <SaveState busy={busy} error={error} savedAt={savedAt} />
      <StepFooter next onNext={next} busy={busy} />
    </div>
  );
}
