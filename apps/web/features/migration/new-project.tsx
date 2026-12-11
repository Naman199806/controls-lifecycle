"use client";
/** Start a migration: pick the source, then the scope (one line first, or a whole plant). */
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, Field, Input, Select } from "@/components/ui/primitives";
import { listLines, listPlants } from "@/features/plants/api";
import type { Line, Plant } from "@/lib/types";
import { createProject } from "./center-api";
import type { Scope, SourceCard } from "./center-types";
import { SourceCards } from "./source-cards";

export function NewProject({ sources }: { sources: SourceCard[] }) {
  const router = useRouter();
  const [source, setSource] = useState<string | null>(null);
  const [scope, setScope] = useState<Scope>("line");
  const [plants, setPlants] = useState<Plant[]>([]);
  const [lines, setLines] = useState<Line[]>([]);
  const [plantId, setPlantId] = useState("");
  const [lineId, setLineId] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    listPlants().then((p) => { setPlants(p); if (p[0]) setPlantId((cur) => cur || p[0].id); }, setError);
  }, []);
  useEffect(() => {
    if (!plantId) return;
    listLines(plantId).then((l) => { setLines(l); setLineId(l[0]?.id ?? ""); }, setError);
  }, [plantId]);

  const card = sources.find((s) => s.key === source);
  const line = lines.find((l) => l.id === lineId);
  const plant = plants.find((p) => p.id === plantId);
  const suggested = card ? `${card.label}, ${scope === "line" ? line?.name ?? "one line" : plant?.name ?? "plant"}` : "";

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!source || !plantId) return;
    setBusy(true);
    setError(null);
    try {
      const p = await createProject({ name: name.trim() || suggested, source, scope, plant_id: plantId,
        line_id: scope === "line" ? lineId || null : null });
      const href = `/migrate/${encodeURIComponent(p.id)}`;
      router.push(href);
      // If the in-app navigation stalls (slow or failed page fetch on the host), load the page directly.
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- deliberate fallback when push stalls
      window.setTimeout(() => { if (!window.location.pathname.startsWith(href)) window.location.assign(href); }, 4000);
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader title="Start a migration"
        subtitle="1. Pick where your data lives today. 2. Start with one line (recommended) or a whole plant." />
      <div className="space-y-5 px-4 py-4">
        <SourceCards sources={sources} selected={source} onSelect={setSource} />
        <form onSubmit={submit} className="grid gap-3 border-t border-line pt-4 md:grid-cols-2 xl:grid-cols-4" aria-label="New migration project">
          <fieldset className="md:col-span-2 xl:col-span-4">
            <legend className="mb-1 text-xs font-medium text-ink">Scope</legend>
            <div className="flex flex-wrap gap-4 text-sm">
              {(["line", "plant"] as const).map((s) => (
                <label key={s} className="inline-flex min-h-10 items-center gap-2">
                  <input type="radio" name="scope" value={s} checked={scope === s} onChange={() => setScope(s)} className="accent-accent" />
                  {s === "line" ? "One line first (recommended: 1 to 2 weeks)" : "Whole plant"}
                </label>
              ))}
            </div>
          </fieldset>
          <Field label="Plant">
            <Select value={plantId} onChange={(e) => setPlantId(e.target.value)} required>
              {plants.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </Select>
          </Field>
          {scope === "line" && (
            <Field label="Line">
              <Select value={lineId} onChange={(e) => setLineId(e.target.value)} required>
                {lines.length === 0 && <option value="">No lines yet</option>}
                {lines.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
              </Select>
            </Field>
          )}
          <Field label="Project name" hint={suggested ? `Default: ${suggested}` : "Pick a source first"}>
            <Input value={name} onChange={(e) => setName(e.target.value)} maxLength={200} placeholder={suggested} />
          </Field>
          <div className="flex items-end">
            <Button type="submit" variant="primary" disabled={!source || !plantId || busy || (scope === "line" && !lineId)}>
              {busy ? "Starting…" : "Start project"}
            </Button>
          </div>
        </form>
        {error != null && <ErrorNotice error={error} />}
        <p className="text-xs text-ink-faint">Read only, always: nothing is written back to your systems in any phase, and stopping is just stopping.</p>
      </div>
    </Card>
  );
}
