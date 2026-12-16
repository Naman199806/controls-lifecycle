"use client";
import { useState } from "react";
import { Button, Card, CardHeader, Input } from "@/components/ui/primitives";
import { bufferName, modelProblems, moveStation } from "./logic";
import { ratioText } from "@/features/metric-source/format";
import type { LineModel, Station } from "./types";

function stopsSummary(s: Station): string {
  if (!s.stops.length) return "No unplanned stops recorded";
  const perHour = s.stops.reduce((a, m) => a + m.events_per_hour, 0);
  const top = [...s.stops].sort((a, b) => b.observed_minutes - a.observed_minutes)[0];
  return `${perHour.toFixed(2)} stops per run hour · top: ${top.label} (${top.mean_minutes.toFixed(0)} min avg)`;
}

function NumberCell({ label, value, step, onChange }: { label: string; value: number; step: string;
  onChange: (v: number) => void }) {
  return (
    <label className="block">
      <span className="mb-0.5 block text-xs font-medium text-ink-muted">{label}</span>
      <div className="w-full md:w-28">
        <Input type="number" inputMode="decimal" step={step} value={Number.isFinite(value) ? value : ""}
          onChange={(e) => onChange(e.target.value === "" ? NaN : Number(e.target.value))} />
      </div>
    </label>
  );
}

/** The engineer's view of the line model: machine order, cycle times, machines per station, scrap, buffers.
 *  Stop patterns come from the data and are shown, not edited here (simulate changes to them as what-ifs). */
export function ModelEditor({ model, onSave, saving, error }: { model: LineModel; saving: boolean; error: string | null;
  onSave: (m: LineModel) => void }) {
  const [draft, setDraft] = useState<LineModel>(model);
  const dirty = JSON.stringify(draft) !== JSON.stringify(model);
  const problems = modelProblems(draft);
  const setStation = (i: number, patch: Partial<Station>) =>
    setDraft((d) => ({ ...d, stations: d.stations.map((s, j) => (j === i ? { ...s, ...patch } : s)) }));
  return (
    <Card>
      <CardHeader title="Line model"
        subtitle="Built from this line's production counts and stops. Enter what the data cannot know, like buffer sizes."
        actions={
          <div className="flex gap-2">
            <Button size="sm" variant="ghost" disabled={!dirty || saving} onClick={() => setDraft(model)}>Discard</Button>
            <Button size="sm" variant="primary" disabled={!dirty || saving || problems.length > 0}
              onClick={() => onSave(draft)}>{saving ? "Saving" : "Save model"}</Button>
          </div>
        } />
      <div className="space-y-3 px-4 py-3">
        {draft.missing.length > 0 && (
          <div className="rounded-md bg-accent-soft px-3 py-2 text-sm text-ink">
            <span className="font-medium">Still to enter:</span> {draft.missing.join("; ")}
          </div>
        )}
        <ol className="space-y-2">
          {draft.stations.map((s, i) => (
            <li key={s.key}>
              <div className="rounded-md border border-line px-3 py-2">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <div className="text-sm font-semibold text-ink"><span className="mr-2 tabular-nums text-ink-faint">{i + 1}</span>{s.name}</div>
                    <div className="text-xs text-ink-muted">{stopsSummary(s)}</div>
                    {s.sources.cycle_seconds && <div className="text-xs text-ink-faint">Cycle: {s.sources.cycle_seconds}</div>}
                  </div>
                  <div className="flex gap-1">
                    <Button size="sm" variant="ghost" aria-label={`Move ${s.name} up`} disabled={i === 0}
                      onClick={() => setDraft((d) => moveStation(d, i, -1))}>Up</Button>
                    <Button size="sm" variant="ghost" aria-label={`Move ${s.name} down`} disabled={i === draft.stations.length - 1}
                      onClick={() => setDraft((d) => moveStation(d, i, 1))}>Down</Button>
                  </div>
                </div>
                <div className="mt-2 grid grid-cols-3 gap-2 md:flex md:gap-3">
                  <NumberCell label="Cycle (s)" step="0.01" value={s.cycle_seconds} onChange={(v) => setStation(i, { cycle_seconds: v })} />
                  <NumberCell label="Machines" step="1" value={s.parallel} onChange={(v) => setStation(i, { parallel: v })} />
                  <NumberCell label="Scrap (%)" step="0.1" value={Math.round(s.scrap_rate * 10000) / 100}
                    onChange={(v) => setStation(i, { scrap_rate: v / 100 })} />
                </div>
              </div>
              {i < draft.buffers.length && (
                <div className="ml-4 flex flex-wrap items-center gap-2 border-l-2 border-dashed border-line-strong py-2 pl-4">
                  <label className="text-xs text-ink-muted" htmlFor={`buf-${i}`}>Buffer {bufferName(draft, i)} (parts)</label>
                  <div className="w-28">
                    <Input id={`buf-${i}`} type="number" inputMode="numeric" step="1" min="0"
                      value={Number.isFinite(draft.buffers[i]) ? draft.buffers[i] : ""}
                      onChange={(e) => setDraft((d) => ({ ...d, buffers: d.buffers.map((b, j) =>
                        (j === i ? (e.target.value === "" ? NaN : Number(e.target.value)) : b)) }))} />
                  </div>
                </div>
              )}
            </li>
          ))}
        </ol>
        {draft.line_stops.length > 0 && (
          <p className="text-xs text-ink-muted">Whole-line stops: {draft.line_stops.map((m) => `${m.label} (${m.events_per_hour.toFixed(2)}/h)`).join(", ")}</p>
        )}
        {draft.actual && (
          <p className="text-xs text-ink-muted">
            Actual in the data window: OEE {ratioText(draft.actual.oee)} · availability {ratioText(draft.actual.availability)} ·
            performance {ratioText(draft.actual.performance)} · quality {ratioText(draft.actual.quality)} ·
            {" "}{Math.round(draft.actual.planned_production_minutes).toLocaleString("en-US")} planned minutes.
          </p>
        )}
        {problems.length > 0 && <ul className="text-sm text-danger">{problems.map((p) => <li key={p}>{p}</li>)}</ul>}
        {error && <p className="text-sm text-danger">{error}</p>}
      </div>
    </Card>
  );
}
