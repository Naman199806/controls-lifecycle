"use client";
/** Import the plant's CAD floor plan (brief 316, using 308's reader): read, check which outline is which line, save.
 *  Nothing is saved until the person presses Save. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader } from "@/components/ui/primitives";
import { answerName } from "@/features/add-files/names-api";
import { previewPlan, savePlan } from "./api";
import { choose, placesFor, proposedChoices } from "./logic";
import type { PlanPreview, PlantMapLine } from "./types";
import { useHandoff } from "@/features/add-files/use-handoff";

const field = "min-h-11 rounded-md border border-line bg-surface px-2 text-sm text-ink md:min-h-0 md:py-1";

export function ImportPlan({ plantId, lines, onSaved }: { plantId: string; lines: ReadonlyArray<PlantMapLine>; onSaved: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [units, setUnits] = useState("");
  const [layer, setLayer] = useState("LINE");
  const [preview, setPreview] = useState<PlanPreview | null>(null);
  const [choices, setChoices] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try { await work(); } catch (e) { setError(e); } finally { setBusy(false); }
  };
  const read = () => run(async () => {
    const got = await previewPlan(plantId, file!, units, layer);
    setPreview(got);
    setChoices(proposedChoices(got.outlines));
  });
  const places = preview ? placesFor(preview.outlines, choices) : [];
  const save = () => run(async () => {
    // A line picked for an outline that calls it something else: that is the person's "yes, the same".
    for (const o of preview!.outlines) {
      const l = lines.find((x) => x.line_id === choices[o.key]);
      if (l && o.name && o.name.toLowerCase() !== l.name.toLowerCase()) await answerName("line", o.name, l.line_id, true);
    }
    await savePlan(plantId, file!, units, layer, places);
    setPreview(null);
    onSaved();
  });
  const reset = <T,>(set: (v: T) => void) => (v: T) => { set(v); setPreview(null); };
  useHandoff("plant_plan", reset(setFile));

  return (
    <Card>
      <CardHeader title="Import the plant's floor plan" subtitle="A DXF drawing with one closed outline per line. It replaces the plan shown now." />
      <div className="space-y-3 px-4 py-3">
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1 text-sm text-ink-muted">Floor plan (DXF)
            <input type="file" accept=".dxf" className="text-sm text-ink" onChange={(e) => reset(setFile)(e.target.files?.[0] ?? null)} />
          </label>
          <label className="flex flex-col gap-1 text-sm text-ink-muted">Layer with the line outlines
            <input className={field} value={layer} onChange={(e) => reset(setLayer)(e.target.value)} />
          </label>
          <label className="flex flex-col gap-1 text-sm text-ink-muted">Units
            <select className={field} value={units} onChange={(e) => reset(setUnits)(e.target.value)}>
              <option value="">As the drawing says</option>
              {["mm", "cm", "m", "in", "ft"].map((u) => <option key={u} value={u}>{u}</option>)}
            </select>
          </label>
          {file && <p className="w-full text-xs text-ink-muted">Chosen: {file.name}</p>}
          <Button disabled={!file || busy} onClick={read}>Read drawing</Button>
        </div>
        {error != null && <ErrorNotice error={error} />}
        {preview && (
          <div className="space-y-2" data-testid="plan-preview">
            <p className="text-sm text-ink">
              {(preview.width_mm / 1000).toFixed(1)} m by {(preview.depth_mm / 1000).toFixed(1)} m
              {preview.units_source === "assumed" && " (the drawing names no units: mm assumed, check the size)"}. Check which outline is which line.
            </p>
            {preview.warnings.map((w) => <p key={w} className="text-xs text-ink-muted">{w}</p>)}
            <ul className="divide-y divide-line rounded-md border border-line">
              {preview.outlines.map((o) => (
                <li key={o.key} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-sm">
                  <span className="text-ink">{o.name || "Unnamed outline"}</span>
                  <select aria-label={`Line for ${o.name || o.key}`} className={field} value={choices[o.key] ?? ""}
                    onChange={(e) => setChoices((c) => choose(c, o.key, e.target.value))}>
                    <option value="">Not a line</option>
                    {lines.map((l) => <option key={l.line_id} value={l.line_id}>{l.name}</option>)}
                  </select>
                </li>
              ))}
            </ul>
            <Button variant="primary" disabled={busy} onClick={save}>Save plan with {places.length} {places.length === 1 ? "line" : "lines"}</Button>
          </div>
        )}
      </div>
    </Card>
  );
}
