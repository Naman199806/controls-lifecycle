"use client";
import { useState } from "react";
import { Button, Card, CardHeader, Field, Input, Select } from "@/components/ui/primitives";
import { CHANGE_KINDS, bufferName, changeText, emptyForm, formToChange, type ChangeForm } from "./logic";
import type { Change, LineModel, SimulateRequest } from "./types";

export interface ProposalOption { id: string; title: string; machine: string | null }

/** Build a what-if: a proposal (its loss becomes fewer stops) or changes entered by hand. */
export function WhatIfForm({ model, proposals, initialProposal, busy, error, onRun }: {
  model: LineModel; proposals: ProposalOption[]; initialProposal: string | null; busy: boolean; error: string | null;
  onRun: (req: SimulateRequest) => void;
}) {
  const [proposal, setProposal] = useState<string>(initialProposal ?? "");
  const [changes, setChanges] = useState<Change[]>([]);
  const [form, setForm] = useState<ChangeForm>(() => emptyForm(model));
  const [formError, setFormError] = useState<string | null>(null);
  const [runs, setRuns] = useState("30");
  const [seed, setSeed] = useState("1");
  const station = model.stations.find((s) => s.key === form.station);
  const set = (patch: Partial<ChangeForm>) => setForm((f) => ({ ...f, ...patch }));
  const add = () => {
    const c = formToChange(form, model);
    if (typeof c === "string") { setFormError(c); return; }
    setFormError(null);
    setChanges((cs) => [...cs, c]);
  };
  const run = () => onRun({
    changes, proposal_id: proposal || null, replications: Number(runs) || 30, seed: Number(seed) || 0,
    label: !proposal && changes.length ? changes.map((c) => changeText(c, model)).join("; ").slice(0, 200) : null,
  });
  return (
    <Card>
      <CardHeader title="What if" subtitle="Try a change on the model before anyone buys anything." />
      <div className="space-y-4 px-4 py-3">
        <Field label="Improvement proposal" hint="Its loss becomes fewer stops (the middle of its expected reduction). Add changes to override.">
          <Select value={proposal} onChange={(e) => setProposal(e.target.value)}>
            <option value="">None: enter changes below</option>
            {proposals.map((p) => <option key={p.id} value={p.id}>{p.title}{p.machine ? ` (${p.machine})` : ""}</option>)}
          </Select>
        </Field>
        <fieldset className="space-y-2">
          <legend className="text-sm font-semibold text-ink">Changes</legend>
          {changes.length > 0 && (
            <ul className="space-y-1 text-sm">
              {changes.map((c, i) => (
                <li key={i} className="flex items-center justify-between gap-2 rounded-md bg-surface-sunken px-2 py-1">
                  <span className="text-ink">{changeText(c, model)}</span>
                  <Button size="sm" variant="ghost" aria-label={`Remove change ${i + 1}`}
                    onClick={() => setChanges((cs) => cs.filter((_, j) => j !== i))}>Remove</Button>
                </li>
              ))}
            </ul>
          )}
          <div className="grid grid-cols-[minmax(0,1fr)] gap-2 sm:grid-cols-2">
            <Field label="Kind">
              <Select value={form.kind} onChange={(e) => set({ kind: e.target.value as ChangeForm["kind"] })}>
                {CHANGE_KINDS.map((k) => <option key={k.kind} value={k.kind}>{k.label}</option>)}
              </Select>
            </Field>
            {form.kind === "buffer" ? (
              <Field label="Buffer">
                <Select value={form.bufferIndex} onChange={(e) => set({ bufferIndex: e.target.value })}>
                  {model.buffers.map((b, i) => <option key={i} value={String(i)}>{bufferName(model, i)} (now {b})</option>)}
                </Select>
              </Field>
            ) : (
              <Field label="Station">
                <Select value={form.station} onChange={(e) => set({ station: e.target.value, reason: "" })}>
                  {model.stations.map((s) => <option key={s.key} value={s.key}>{s.name}</option>)}
                </Select>
              </Field>
            )}
            {form.kind === "reduce_stop" && <>
              <Field label="Stop reason">
                <Select value={form.reason} onChange={(e) => set({ reason: e.target.value })}>
                  <option value="">Every reason</option>
                  {station?.stops.map((m) => <option key={m.label} value={m.reason_code ?? m.label}>{m.label}</option>)}
                </Select>
              </Field>
              <Field label="Reduction (%)">
                <div className="flex gap-2">
                  <div className="w-20 shrink-0">
                    <Input type="number" inputMode="decimal" value={form.percent} onChange={(e) => set({ percent: e.target.value })} />
                  </div>
                  <Select aria-label="Reduce" className="min-w-0 flex-1" value={form.target} onChange={(e) => set({ target: e.target.value as ChangeForm["target"] })}>
                    <option value="frequency">fewer stops</option>
                    <option value="duration">shorter stops</option>
                  </Select>
                </div>
              </Field>
            </>}
            {form.kind === "cycle" && (
              <Field label={`New cycle (s)${station ? `, now ${station.cycle_seconds.toFixed(2)}` : ""}`}>
                <Input type="number" inputMode="decimal" step="0.01" value={form.cycle} onChange={(e) => set({ cycle: e.target.value })} />
              </Field>
            )}
            {form.kind === "buffer" && (
              <Field label="New capacity (parts)">
                <Input type="number" inputMode="numeric" value={form.capacity} onChange={(e) => set({ capacity: e.target.value })} />
              </Field>
            )}
            {form.kind === "add_machine" && (
              <Field label="Machines to add">
                <Input type="number" inputMode="numeric" value={form.count} onChange={(e) => set({ count: e.target.value })} />
              </Field>
            )}
            {form.kind === "scrap" && (
              <Field label={`New scrap (%)${station ? `, now ${(station.scrap_rate * 100).toFixed(2)}` : ""}`}>
                <Input type="number" inputMode="decimal" value={form.scrapPercent} onChange={(e) => set({ scrapPercent: e.target.value })} />
              </Field>
            )}
          </div>
          <div className="flex items-center gap-3">
            <Button size="sm" onClick={add}>Add change</Button>
            {formError && <span className="text-sm text-danger">{formError}</span>}
          </div>
        </fieldset>
        <div className="grid grid-cols-2 gap-2">
          <Field label="Runs" hint="More runs, tighter ranges"><Input type="number" inputMode="numeric" value={runs} onChange={(e) => setRuns(e.target.value)} /></Field>
          <Field label="Seed" hint="Same seed, same numbers"><Input type="number" inputMode="numeric" value={seed} onChange={(e) => setSeed(e.target.value)} /></Field>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Button variant="primary" onClick={run} disabled={busy || (!proposal && !changes.length)}>
            {busy ? "Simulating" : "Run simulation"}
          </Button>
          {error && <span className="text-sm text-danger">{error}</span>}
        </div>
      </div>
    </Card>
  );
}
