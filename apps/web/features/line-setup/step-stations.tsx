"use client";
/** Step 2: stations in flow order (brief 196). Add, rename, drag (or use the arrows) to reorder, mark the bottleneck,
 *  optional buffer after a station. Every change is saved as it is made, and stations keep their id, so the
 *  machines, history, stops and work orders on them stay attached. */
import { useState } from "react";
import { Button, Field, Input } from "@/components/ui/primitives";
import { ImportPanel, StartPaths } from "./fast-paths";
import { LineMap } from "./line-map";
import { saveStations } from "./api";
import { moveItem, stationNameProblem } from "./logic";
import type { Setup, StationDraft } from "./types";
import { SaveState, StepFooter, useSaver } from "./wizard-bits";

const draftsOf = (s: Setup): StationDraft[] => s.stations.map((x) => ({ id: x.id, name: x.name, is_bottleneck: x.is_bottleneck, buffer_after: x.buffer_after }));

export function StationsStep({ setup, onSaved, goto }: { setup: Setup; onSaved: (s: Setup) => void; goto: (n: number) => void }) {
  const { save, busy, error, savedAt } = useSaver(onSaved);
  const [name, setName] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [drag, setDrag] = useState<string | null>(null);
  const [edit, setEdit] = useState<Record<string, string>>({});
  const drafts = draftsOf(setup);
  const apply = (next: StationDraft[]) => save(() => saveStations(setup.line_id, next, 2));
  const reorder = (id: string, to: number) => apply(moveItem(drafts.map((d) => d.id!), id, to).map((i) => drafts.find((d) => d.id === i)!));
  const patch = (id: string, p: Partial<StationDraft>) => apply(drafts.map((d) => (d.id === id ? { ...d, ...p } : p.is_bottleneck ? { ...d, is_bottleneck: false } : d)));

  async function add(e: React.FormEvent) {
    e.preventDefault();
    const p = stationNameProblem(name, drafts.map((d) => d.name));
    setProblem(p);
    if (p) return;
    if (await apply([...drafts, { name: name.trim() }])) setName("");
  }
  async function rename(id: string, value: string) {
    setEdit((c) => Object.fromEntries(Object.entries(c).filter(([k]) => k !== id)));
    const cur = drafts.find((d) => d.id === id);
    if (!cur || value.trim() === cur.name) return;
    const p = stationNameProblem(value, drafts.filter((d) => d.id !== id).map((d) => d.name));
    if (p) { setProblem(p); return; }
    setProblem(null);
    await patch(id, { name: value.trim() });
  }

  return (
    <div className="space-y-5">
      <p className="text-sm text-ink-muted">List the stations in the order product flows through them. Drag a row, or use the arrows. Mark the one that limits the whole line (the bottleneck).</p>
      {setup.stations.length === 0 && <StartPaths line={setup} onSaved={onSaved} />}
      <ol className="space-y-2" aria-label="Stations in flow order">
        {setup.stations.map((st, i) => (
          <li key={st.id} draggable onDragStart={() => setDrag(st.id)} onDragOver={(e) => { if (drag) e.preventDefault(); }}
            onDrop={(e) => { e.preventDefault(); if (drag && drag !== st.id) void reorder(drag, i); setDrag(null); }} onDragEnd={() => setDrag(null)}
            className={`flex flex-wrap items-center gap-2 rounded-md border bg-surface px-3 py-2 ${drag === st.id ? "opacity-50" : ""} ${st.is_bottleneck ? "border-accent-strong" : "border-line"}`} data-testid="station-row">
            <span aria-hidden className="cursor-grab select-none text-ink-faint" title="Drag to reorder">⠿</span>
            <span className="w-6 text-sm tabular-nums text-ink-muted">{i + 1}</span>
            <Input className="h-10 min-w-40 flex-1" aria-label={`Station ${i + 1} name`} value={edit[st.id] ?? st.name}
              onChange={(e) => setEdit((c) => ({ ...c, [st.id]: e.target.value }))} onBlur={(e) => void rename(st.id, e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} />
            <label className="flex min-h-10 items-center gap-2 text-sm text-ink">
              <input type="radio" name="bottleneck" checked={st.is_bottleneck} onChange={() => void patch(st.id, { is_bottleneck: true })} aria-label={`${st.name} is the bottleneck`} />
              Bottleneck
            </label>
            {i < setup.stations.length - 1 && (
              <label className="flex items-center gap-1 text-xs text-ink-muted">Buffer after
                <Input className="h-9 w-20" inputMode="numeric" aria-label={`Buffer after ${st.name} (units)`} defaultValue={st.buffer_after ?? ""}
                  onBlur={(e) => { const v = e.target.value.trim(); const n = v === "" ? null : Number(v); if (n === st.buffer_after || (n !== null && (!Number.isInteger(n) || n < 0))) return; void patch(st.id, { buffer_after: n }); }} />
              </label>
            )}
            <span className="ml-auto flex gap-1">
              <Button className="min-h-10 min-w-10" aria-label={`Move ${st.name} up`} disabled={i === 0 || busy} onClick={() => void reorder(st.id, i - 1)}>↑</Button>
              <Button className="min-h-10 min-w-10" aria-label={`Move ${st.name} down`} disabled={i === setup.stations.length - 1 || busy} onClick={() => void reorder(st.id, i + 1)}>↓</Button>
              <Button variant="danger" className="min-h-10" aria-label={`Remove ${st.name}`} disabled={busy || st.machines.length > 0} title={st.machines.length ? "Move its machines to another station first" : undefined}
                onClick={() => void apply(drafts.filter((d) => d.id !== st.id))}>Remove</Button>
            </span>
            {st.machines.length > 0 && <p className="w-full pl-8 text-xs text-ink-muted">{st.machines.length} {st.machines.length === 1 ? "machine" : "machines"} here: {st.machines.map((m) => m.name).join(", ")}</p>}
          </li>
        ))}
      </ol>
      <form onSubmit={add} className="flex flex-wrap items-end gap-3">
        <div className="min-w-48 flex-1"><Field label="Add a station" hint={problem ?? undefined}>
          <Input className="h-10" value={name} onChange={(e) => setName(e.target.value)} placeholder="Filler" aria-invalid={!!problem} />
        </Field></div>
        <Button type="submit" variant="primary" className="h-10" disabled={busy}>Add station</Button>
      </form>
      <ImportPanel line={setup} onSaved={onSaved} />
      {setup.stations.length > 0 && <div className="space-y-1"><h3 className="text-sm font-semibold text-ink">Line map</h3><LineMap stations={setup.stations} /></div>}
      <SaveState busy={busy} error={error} savedAt={savedAt} />
      <StepFooter back onBack={() => goto(1)} next onNext={() => goto(3)} nextLabel="Continue to machines" disabled={setup.stations.length === 0} />
    </div>
  );
}
