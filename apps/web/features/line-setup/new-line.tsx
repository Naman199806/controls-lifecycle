"use client";
/** /lines/new (brief 196): name the line and pick how to start: from scratch, copy another line, or the sample
 *  packaging line (labelled sample). Then the wizard opens. */
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, Field, Input, PageHeader, Select } from "@/components/ui/primitives";
import { listLines, listPlants } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { openCreated } from "@/lib/open-created";
import type { Line } from "@/lib/types";
import { importAssets, listUnfinished, startLine } from "./api";

type Way = "scratch" | "copy" | "sample";

function NewLineInner() {
  const params = useSearchParams();
  const plants = useLoad(() => listPlants(), []);
  const [pickedPlant, setPlantId] = useState(params.get("plant") ?? "");
  const plantId = pickedPlant || plants.data?.[0]?.id || "";
  const [name, setName] = useState("");
  const [way, setWay] = useState<Way>("scratch");
  const [source, setSource] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [lines, setLines] = useState<Line[]>([]);
  useEffect(() => {
    let live = true;
    (async () => { const out: Line[] = []; for (const p of plants.data ?? []) out.push(...(await listLines(p.id))); if (live) setLines(out); })().catch(() => {});
    return () => { live = false; };
  }, [plants.data]);
  const open = useLoad(() => listUnfinished(plantId || undefined), [plantId]);

  if (plants.error != null) return <ErrorNotice error={plants.error} />;
  if (!plants.data) return <SkeletonRows rows={4} label="Loading plants" />;
  if (plants.data.length === 0) return <div className="mx-auto max-w-3xl"><PageHeader title="Add a line" description="Add a plant first, then its lines." /><Link className="font-medium text-accent underline" href="/plants">Go to plants</Link></div>;

  async function create(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) { setProblem("Give the line a name."); return; }
    if (way === "copy" && !source) { setProblem("Choose the line to copy."); return; }
    setProblem(null); setBusy(true); setError(null);
    try {
      const made = await startLine(plantId, name.trim(), way === "copy" ? source : null);
      if (way === "sample") await importAssets(made.line_id, [], true);
      openCreated(`/lines/${encodeURIComponent(made.line_id)}/setup?step=1`);
    } catch (err) { setError(err); setBusy(false); }
  }
  const unfinished = open.data ?? [];
  return (
    <div className="mx-auto max-w-3xl">
      <Breadcrumbs items={[{ label: "Plants", href: "/plants" }, { label: "Add a line" }]} />
      <PageHeader title="Add a line" description="Name it, then five short steps. You can stop any time and continue later." />
      {unfinished.length > 0 && (
        <Card>
          <CardHeader title="Pick up where you left off" subtitle="Lines you started and have not finished." />
          <ul className="divide-y divide-line px-4">{unfinished.map((u) => (
            <li key={u.line_id} className="flex min-h-11 items-center justify-between gap-2 py-2">
              <span className="text-ink">{u.name} <span className="text-xs text-ink-muted">· reached step {u.step} of 5</span></span>
              <Link className="text-sm font-medium text-accent hover:underline" href={`/lines/${encodeURIComponent(u.line_id)}/setup`}>Continue</Link>
            </li>))}
          </ul>
        </Card>
      )}
      <form onSubmit={create} className="mt-4 space-y-5 rounded-lg border border-line bg-surface p-4 md:p-6">
        <div className="grid gap-4 md:grid-cols-2">
          <Field label="Plant"><Select className="h-10" value={plantId} onChange={(e) => setPlantId(e.target.value)}>{plants.data.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select></Field>
          <Field label="Line name" hint={problem ?? undefined}><Input className="h-10" value={name} onChange={(e) => setName(e.target.value)} placeholder="Line 3 – Filling" aria-invalid={!!problem} /></Field>
        </div>
        <fieldset className="space-y-2">
          <legend className="text-sm font-semibold text-ink">How do you want to start?</legend>
          {([
            ["scratch", "Start from scratch", "Fill in each step yourself."],
            ["copy", "Copy an existing line", "Take its stations and machines as a template. Serial numbers and people are not copied."],
            ["sample", "Start from the sample packaging line", "Seven made-up machines, labelled sample, so you can see how it works. Change them to match your line."],
          ] as [Way, string, string][]).map(([w, label, hint]) => (
            <label key={w} className={`flex min-h-11 cursor-pointer items-start gap-3 rounded-md border px-3 py-2 ${way === w ? "border-accent-strong bg-accent-soft" : "border-line"}`}>
              <input type="radio" name="way" className="mt-1" checked={way === w} onChange={() => setWay(w)} />
              <span><span className="block text-sm font-medium text-ink">{label}</span><span className="block text-xs text-ink-muted">{hint}</span></span>
            </label>
          ))}
          {way === "copy" && (
            <Field label="Line to copy"><Select className="h-10" value={source} onChange={(e) => setSource(e.target.value)}>
              <option value="">Choose…</option>{lines.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
            </Select></Field>
          )}
        </fieldset>
        {error != null && <ErrorNotice error={error} />}
        <Button type="submit" variant="primary" className="min-h-11 md:min-h-0" disabled={busy}>{busy ? "Creating…" : "Create the line and start"}</Button>
      </form>
    </div>
  );
}

export function NewLine() {
  return <Suspense fallback={<SkeletonRows rows={4} />}><NewLineInner /></Suspense>;
}
