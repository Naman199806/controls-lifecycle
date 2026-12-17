"use client";
/** Build a custom KPI from existing measures: preview against last month first, then save. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, Field, Input, Select, Table, Td, Th } from "@/components/ui/primitives";
import { kpiLibrary } from "./api";
import { formatMetric } from "@/features/metric-source/format";
import { customProblem } from "./logic";
import type { CustomIn, Library, Preview } from "./types";

const OPS: { value: CustomIn["op"]; label: string }[] = [
  { value: "ratio", label: "Ratio (first / second)" }, { value: "sum", label: "Sum" },
  { value: "average", label: "Average per day with data" }, { value: "per_unit", label: "Per good unit" },
];

export function CustomForm({ library, onSaved, onCancel }: { library: Library; onSaved: () => void; onCancel: () => void }) {
  const [form, setForm] = useState<CustomIn>({ name: "", definition: "", department_key: "production", unit: "", direction: "down", owner_kind: "line", op: "ratio", measures: [] });
  const [preview, setPreview] = useState<Preview | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const set = (patch: Partial<CustomIn>) => { setForm((f) => ({ ...f, ...patch })); setPreview(null); };
  const slots = form.op === "ratio" ? 2 : form.op === "sum" ? Math.min(form.measures.length + 1, 6) : 1;
  const pick = (i: number, value: string) => {
    const next = [...form.measures]; next[i] = value;
    set({ measures: next.filter(Boolean) });
  };
  const problem = customProblem(form);
  async function run(work: () => Promise<unknown>) {
    setBusy(true); setError(null);
    try { await work(); } catch (e) { setError(e); } finally { setBusy(false); }
  }
  return (
    <Card className="mb-4" data-testid="custom-form">
      <CardHeader title="New custom KPI" subtitle="Built from existing measures. It is marked as custom and needs a written definition." />
      <div className="grid gap-3 p-4 sm:grid-cols-2">
        <Field label="Name"><Input value={form.name} maxLength={80} onChange={(e) => set({ name: e.target.value })} /></Field>
        <Field label="Department">
          <Select aria-label="Department" value={form.department_key} onChange={(e) => set({ department_key: e.target.value })}>
            {library.departments.map((d) => <option key={d.key} value={d.key}>{d.name}</option>)}
          </Select>
        </Field>
        <div className="sm:col-span-2">
          <Field label="Written definition" hint="What it means and why it matters, in words.">
            <Input value={form.definition} maxLength={1000} onChange={(e) => set({ definition: e.target.value })} />
          </Field>
        </div>
        <Field label="Calculation">
          <Select aria-label="Calculation" value={form.op} onChange={(e) => set({ op: e.target.value as CustomIn["op"], measures: [] })}>
            {OPS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </Select>
        </Field>
        {Array.from({ length: slots }, (_, i) => (
          <Field key={i} label={form.op === "ratio" ? (i ? "Divided by" : "Measure") : `Measure ${slots > 1 ? i + 1 : ""}`.trim()}>
            <Select aria-label={form.op === "ratio" ? (i ? "Divided by" : "Measure") : `Measure ${slots > 1 ? i + 1 : ""}`.trim()} value={form.measures[i] ?? ""} onChange={(e) => pick(i, e.target.value)}>
              <option value="">Pick a measure</option>
              {Object.entries(library.measures).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
            </Select>
          </Field>
        ))}
        <Field label="Unit (optional)"><Input value={form.unit} maxLength={20} onChange={(e) => set({ unit: e.target.value })} /></Field>
        <Field label="Good direction">
          <Select aria-label="Good direction" value={form.direction} onChange={(e) => set({ direction: e.target.value as CustomIn["direction"] })}>
            <option value="up">Higher is better</option><option value="down">Lower is better</option>
          </Select>
        </Field>
        <Field label="Measured per">
          <Select aria-label="Measured per" value={form.owner_kind} onChange={(e) => set({ owner_kind: e.target.value as CustomIn["owner_kind"] })}>
            <option value="line">Line</option><option value="machine">Machine</option><option value="department">Department</option>
          </Select>
        </Field>
      </div>
      {error != null && <div className="px-4 pb-2"><ErrorNotice error={error} /></div>}
      {preview && (
        <div className="px-4 pb-3" data-testid="custom-preview">
          <p className="mb-2 text-sm text-ink-muted">{preview.formula_text}, {preview.month_start} to {preview.month_end}</p>
          <div className="overflow-x-auto">
            <Table>
              <thead><tr><Th>Owner</Th><Th>Value</Th><Th>Inputs</Th></tr></thead>
              <tbody>{preview.owners.map((o) => (
                <tr key={o.owner_id}><Td>{o.name}</Td><Td>{formatMetric(o.value, form.unit ?? "")}</Td><Td>{o.formula}</Td></tr>
              ))}</tbody>
            </Table>
          </div>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2 border-t border-line px-4 py-3">
        <Button disabled={busy || problem !== null} onClick={() => run(async () => setPreview(await kpiLibrary.preview(form)))}>Preview last month</Button>
        <Button variant="primary" disabled={busy || !preview} onClick={() => run(async () => { await kpiLibrary.create(form); onSaved(); })}>Save KPI</Button>
        <Button variant="ghost" onClick={onCancel}>Cancel</Button>
        {problem && <span className="text-xs text-ink-muted">{problem}</span>}
      </div>
    </Card>
  );
}
