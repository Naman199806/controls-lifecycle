"use client";
/** Plant and line picker for line-first pages: the URL's `?line=` is the source of truth. */
import { useEffect, useState } from "react";
import { Field, Select } from "@/components/ui/primitives";
import { listLines, listPlants } from "@/features/plants/api";
import { useLoad } from "@/features/plants/use-load";
import type { Line, Plant } from "@/lib/types";

export function useLineContext(lineId: string | null) {
  const plants = useLoad(() => listPlants(), []);
  const [plantId, setPlantId] = useState<string | null>(null);
  const [lines, setLines] = useState<Line[] | null>(null);
  const [lineError, setLineError] = useState<unknown>(null);
  const firstPlant = plants.data?.[0]?.id ?? null;

  // the line's plant, else the first plant
  useEffect(() => {
    let live = true;
    (async () => {
      const ps: Plant[] = plants.data ?? [];
      if (!ps.length) return;
      if (lineId) {
        for (const p of ps) {
          const ls = await listLines(p.id);
          if (ls.some((l) => l.id === lineId)) { if (live) { setPlantId(p.id); setLines(ls); } return; }
        }
      }
      if (live && !plantId) setPlantId(firstPlant);
    })().catch((e) => { if (live) setLineError(e); });
    return () => { live = false; };
  }, [plants.data, lineId, firstPlant, plantId]);

  useEffect(() => {
    let live = true;
    if (plantId) listLines(plantId).then((ls) => { if (live) setLines(ls); }, (e) => { if (live) setLineError(e); });
    return () => { live = false; };
  }, [plantId]);

  return { plants: plants.data, plantId, setPlantId, lines, error: plants.error ?? lineError };
}

export function LinePicker({ plants, plantId, lines, lineId, onPlant, onLine, allowNone = true }: {
  plants: Plant[] | null; plantId: string | null; lines: Line[] | null; lineId: string | null;
  onPlant: (id: string) => void; onLine: (id: string | null) => void; allowNone?: boolean;
}) {
  return (
    <div className="grid gap-3 sm:grid-cols-2 md:max-w-xl">
      <Field label="Plant">
        <Select value={plantId ?? ""} onChange={(e) => onPlant(e.target.value)} disabled={!plants}>
          {(plants ?? []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </Select>
      </Field>
      <Field label="Line">
        <Select value={lineId ?? ""} onChange={(e) => onLine(e.target.value || null)} disabled={!lines}>
          {allowNone && <option value="">All lines (roll-up)</option>}
          {!allowNone && !lineId && <option value="">Pick a line</option>}
          {(lines ?? []).map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
        </Select>
      </Field>
    </div>
  );
}
