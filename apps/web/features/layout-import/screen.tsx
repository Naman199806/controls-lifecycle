"use client";
/**
 * Brief 317: upload the plant's DXF floor plan. Read it, check what was read, match each footprint to a machine, set the
 * scale if the drawing's is wrong, confirm. The result is a layout draft for the editor; publishing stays with the person.
 */
import { useEffect, useState, type MouseEvent } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, Field, Input, Select } from "@/components/ui/primitives";
import { openEditor, saveDraft } from "../layout-editor/api";
import { drawingFrom } from "../layout-editor/logic";
import { getDraft, markReplaced } from "../draft-layout/api";
import { PictureUnderlay } from "./picture";
import { createMachine, listMachines } from "../plants/api";
import { answerName } from "@/features/add-files/names-api";
import { useLoad } from "../plants/use-load";
import { confirm, jobStatus, preview as readDrawing, saveBackground } from "./api";
import {
  chooseMachine, confirmBody, draftFrom, explain, fileProblem, initialChoices, keepLinks, loadPending, planHref, savePending, scaleBetween, untickedKeys, UNITS,
} from "./logic";
import type { Choices, Pending, Preview } from "./types";
import { useHandoff } from "@/features/add-files/use-handoff";

const POLL_MS = 3000;
type Point = [number, number];
const metres = (mm: number) => (mm / 1000).toFixed(1);

export function ImportScreen({ lineId, onDone }: { lineId: string; onDone: () => void }) {
  const machines = useLoad(() => listMachines(lineId), [lineId]);
  // Footprints a person ticked "create" on, and the ones whose machine they picked by hand (their yes to the name).
  const [create, setCreate] = useState<Record<string, boolean>>({});
  const [named, setNamed] = useState<Record<string, boolean>>({});
  const [file, setFile] = useState<File | null>(null);
  const [units, setUnits] = useState("");
  const [layers, setLayers] = useState("");
  const [pending, setPending] = useState<Pending | null>(() => loadPending(lineId, window.localStorage));
  const [result, setResult] = useState<{ preview: Preview; jobId?: string; name: string } | null>(null);
  const [choices, setChoices] = useState<Choices>({});
  const [scale, setScale] = useState(1);
  const [picks, setPicks] = useState<Point[] | null>(null);
  const [distance, setDistance] = useState("");
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState("");
  const [error, setError] = useState<unknown>(null);

  const remember = (p: Pending | null) => { savePending(lineId, p, window.localStorage); setPending(p); };
  const fail = (e: unknown) => { const words = explain(e); if (words) setRefused(words); else setError(e); };
  const clear = () => { setRefused(""); setError(null); };
  const show = (preview: Preview, name: string, jobId?: string) => {
    setResult({ preview, name, jobId });
    setChoices(initialChoices(preview.items));
    setCreate({});
    setNamed({});
    setScale(1);
    setPicks(null);
  };

  // A large drawing is read by the worker: ask until it is done, also after leaving and coming back.
  useEffect(() => {
    if (!pending) return;
    let live = true;
    let timer: ReturnType<typeof setTimeout>;
    const ask = async () => {
      try {
        const job = await jobStatus(pending.jobId);
        if (!live) return;
        const state = job.state as string;
        if (state === "succeeded" && job.result) return show(job.result as unknown as Preview, pending.fileName, pending.jobId);
        if (state === "failed" || state === "interrupted" || state === "succeeded") {
          setRefused(`That drawing could not be read: ${job.error?.message ?? "the reading was interrupted"}. Choose the file again.`);
          return remember(null);
        }
      } catch (e) {
        if (!live) return;
        const status = (e as { status?: number }).status;
        if (status === 404) { setRefused("That drawing is no longer kept. Choose the file again."); return remember(null); }
        setError(e);
      }
      timer = setTimeout(ask, POLL_MS);
    };
    if (result?.jobId !== pending.jobId) void ask();
    return () => { live = false; clearTimeout(timer); };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only a new job starts a new round of asking
  }, [pending?.jobId]);

  const choose = (chosen: File | null) => {
    clear();
    setFile(chosen);
    setResult(null);
    remember(null);
    if (chosen) setRefused(fileProblem(chosen.name, chosen.size) ?? "");
  };

  useHandoff("floor_plan", choose);

  const read = async (chosenUnits = units) => {
    if (!file || fileProblem(file.name, file.size)) return;
    clear();
    setBusy(true);
    setResult(null);
    try {
      const got = await readDrawing(lineId, file, chosenUnits, layers, machines.data ?? []);
      if ("jobId" in got) remember({ jobId: got.jobId, fileName: file.name });
      else { remember(null); show(got.preview, file.name); }
    } catch (e) { fail(e); } finally { setBusy(false); }
  };

  const use = async () => {
    if (!result) return;
    const p = result.preview;
    clear();
    setBusy(true);
    try {
      const final: Choices = { ...choices };
      for (const i of p.items) {
        if (!final[i.key]?.use) continue;
        if (create[i.key]) {
          const made = await createMachine(lineId, { name: i.name });
          final[i.key] = { ...final[i.key], machine: made.id };
          setChoices((all) => ({ ...all, [i.key]: final[i.key] }));
          setCreate((all) => ({ ...all, [i.key]: false }));
        } else if (named[i.key] && final[i.key].machine && i.name) {
          await answerName("machine", i.name, final[i.key].machine, true);
        }
      }
      const confirmed = await confirm(lineId, confirmBody({ width_mm: p.width_mm!, height_mm: p.height_mm! }, p.items, final, scale));
      const background = p.background_svg ? await saveBackground(lineId, file, units, layers, result.jobId, untickedKeys(p.items, choices)) : null;
      const plan = draftFrom(confirmed, background, scale, result.name);
      // Over a draft (brief 343) the plan keeps which machine feeds which, and ends the "not to scale" marking.
      const made = (await getDraft(lineId, false).catch(() => null))?.made;
      const before = made ? (await openEditor(lineId)).saved : null;
      const saved = await saveDraft(lineId, before ? keepLinks(plan, drawingFrom(before.layout)) : plan);
      if (made) await markReplaced(lineId, saved.layout.version);
      machines.reload();
      remember(null);
      onDone();
    } catch (e) { fail(e); setBusy(false); }
  };

  const p = result?.preview;
  const width = p?.width_mm ?? 0, height = p?.height_mm ?? 0;
  const href = p?.background_svg ? planHref(p.background_svg) : null;
  const chosen = p ? p.items.filter((i) => choices[i.key]?.use).length : 0;

  const pick = (e: MouseEvent<SVGSVGElement>) => {
    if (!picks || picks.length >= 2) return;
    const q = new DOMPoint(e.clientX, e.clientY).matrixTransform(e.currentTarget.getScreenCTM()!.inverse());
    setPicks([...picks, [q.x, q.y]]);
  };
  const applyScale = () => {
    const k = picks?.length === 2 ? scaleBetween(picks[0], picks[1], Number(distance) * 1000) : null;
    if (k === null) return;
    setScale(k);
    setPicks(null);
    setDistance("");
  };

  return (
    <div className="space-y-3" data-testid="floor-plan-import">
      <Card>
        <CardHeader title="Import the floor plan" subtitle="An ASCII DXF of the line's area. A DWG must be saved as DXF first. Nothing is published." />
        <div className="flex flex-wrap items-end gap-3 p-4">
          <Field label="Floor plan (DXF)">
            <input type="file" accept=".dxf,.dwg" className="text-sm text-ink" onChange={(e) => choose(e.target.files?.[0] ?? null)} />
          </Field>
          <Field label="Layers that hold machines">
            <Input value={layers} placeholder="MACH,EQUIP,MACHINE" onChange={(e) => setLayers(e.target.value)} />
          </Field>
          <Field label="Units">
            <Select value={units} onChange={(e) => { setUnits(e.target.value); if (result && file) void read(e.target.value); }}>
              <option value="">As the drawing says</option>
              {UNITS.map((u) => <option key={u} value={u}>{u}</option>)}
            </Select>
          </Field>
          {file && <p className="w-full text-xs text-ink-muted">Chosen: {file.name}</p>}
          <Button variant="primary" disabled={!file || busy || !!pending || !machines.data || !!fileProblem(file.name, file.size)} onClick={() => read()}>Read drawing</Button>
        </div>
      </Card>

      {!result && !pending && <PictureUnderlay lineId={lineId} onDone={onDone} />}

      {refused && <p role="alert" className="rounded-md border border-danger/40 bg-danger-soft px-3 py-2 text-sm text-danger">{refused}</p>}
      {machines.error != null && <ErrorNotice error={machines.error} />}
      {error != null && <ErrorNotice error={error} />}
      {busy && <p role="status" className="text-sm text-ink-muted">Working…</p>}
      {pending && !result && (
        <Card className="space-y-2 p-4">
          <p role="status" className="text-sm text-ink">Reading {pending.fileName} in the background. A large drawing takes a few minutes. You can leave this page and come back.</p>
          <progress className="w-full" aria-label="Reading the drawing" />
          <Button size="sm" onClick={() => remember(null)}>Stop waiting</Button>
        </Card>
      )}

      {p && (
        <>
          <Card>
            <CardHeader title="What was read" subtitle={`${metres(width * scale)} m by ${metres(height * scale)} m, ${p.items.length} footprints`} />
            <div className="space-y-2 p-4 text-sm text-ink">
              {p.needs.includes("units") && <p className="font-medium text-danger">The drawing names no units, so millimetres are assumed. {file ? "Choose its units above" : "Choose the file again, pick its units and read it"} if the size is wrong.</p>}
              {p.warnings.length > 0 && <ul aria-label="Warnings" className="list-disc pl-5 text-ink-muted">{p.warnings.map((w) => <li key={w}>{w}</li>)}</ul>}
              <ul aria-label="Layers" className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-muted">
                {p.layers?.map((l) => <li key={l.name}>{l.name}: {l.entities}, {l.role === "background" ? "drawn behind" : `${l.role} layer`}</li>)}
              </ul>
              <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="The drawing as read" data-testid="import-drawing" onClick={pick}
                className={`block max-h-96 w-full rounded-md border border-line bg-surface ${picks && picks.length < 2 ? "cursor-crosshair" : ""}`}>
                {href && <image href={href} width={width} height={height} opacity={0.5} />}
                {p.items.map((i) => (
                  <polygon key={i.key} points={i.footprint_mm.map((q) => q.join(",")).join(" ")} vectorEffect="non-scaling-stroke"
                    className={choices[i.key]?.use ? "fill-accent-soft stroke-accent-strong" : "fill-none stroke-line-strong"} />
                ))}
                {picks?.map(([x, y], n) => <circle key={n} data-pick cx={x} cy={y} r={width / 120} className="fill-danger" />)}
              </svg>
              <div className="flex flex-wrap items-end gap-2">
                {!picks && <Button size="sm" onClick={() => setPicks([])}>Set scale from two points</Button>}
                {picks && picks.length < 2 && <p role="status">Click {picks.length ? "the second point" : "the first point"} on the drawing.</p>}
                {picks?.length === 2 && (
                  <>
                    <Field label="Real distance between the two points (metres)">
                      <Input type="number" min={0} step="any" value={distance} onChange={(e) => setDistance(e.target.value)} />
                    </Field>
                    <Button size="sm" disabled={!(Number(distance) > 0)} onClick={applyScale}>Apply scale</Button>
                  </>
                )}
                {(picks || scale !== 1) && <Button size="sm" variant="ghost" onClick={() => { setPicks(null); setScale(1); setDistance(""); }}>Use the drawing&apos;s scale</Button>}
                <Field label="Or the real width of the whole drawing (metres)">
                  <Input type="number" min={0} step="any" key={scale} defaultValue={metres(width * scale)}
                    onBlur={(e) => { const v = Number(e.currentTarget.value) * 1000; if (v > 0 && e.currentTarget.value !== metres(width * scale)) setScale(v / width); }} />
                </Field>
              </div>
            </div>
          </Card>
          <Card>
            <CardHeader title="Match the footprints to machines" subtitle="Untick what should not be on the layout." />
            {p.items.length === 0 && <p className="p-4 text-sm text-ink-muted">No footprints were found. Name the layer that holds the machines and read the drawing again.</p>}
            <ul aria-label="Footprints" className="divide-y divide-line">
              {p.items.map((i) => {
                const name = i.name || `${i.kind} on ${i.layer}`;
                const c = choices[i.key];
                return (
                  <li key={i.key} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2 text-sm">
                    <label className="flex min-h-11 items-center gap-2 text-ink md:min-h-0">
                      <input type="checkbox" checked={c?.use ?? false} onChange={(e) => setChoices((all) => ({ ...all, [i.key]: { ...all[i.key], use: e.target.checked } }))} />
                      {name} <span className="text-xs text-ink-muted">{i.kind}, layer {i.layer}</span>
                    </label>
                    {i.kind !== "conveyor" && (
                      <div className="w-64">
                        <Select aria-label={`Machine for ${name}`} value={c?.machine ?? ""} disabled={create[i.key]}
                          onChange={(e) => { setChoices((all) => chooseMachine(all, i.key, e.target.value)); setNamed((all) => ({ ...all, [i.key]: true })); }}>
                          <option value="">Not a machine</option>
                          {machines.data?.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
                        </Select>
                      </div>
                    )}
                    {i.kind !== "conveyor" && i.name && !c?.machine && !machines.data?.some((m) => m.name.toLowerCase() === i.name.toLowerCase()) && (
                      <label className="flex min-h-11 w-full items-center gap-2 text-ink-muted md:min-h-0">
                        <input type="checkbox" checked={create[i.key] ?? false}
                          onChange={(e) => {
                            setCreate((all) => ({ ...all, [i.key]: e.target.checked }));
                            if (e.target.checked) setChoices((all) => ({ ...all, [i.key]: { ...all[i.key], use: true } }));
                          }} />
                        Create machine “{i.name}” on this line
                      </label>
                    )}
                  </li>
                );
              })}
            </ul>
            <div className="space-y-2 border-t border-line p-4">
              {(p.machines_unmatched?.length ?? 0) > 0 && <p className="text-xs text-ink-muted">No footprint was matched by name to: {p.machines_unmatched!.join(", ")}. Expected a footprint named like each: choose it above if the drawing calls it something else.</p>}
              <Button variant="primary" disabled={busy || chosen === 0} onClick={use}>Open in the editor with {chosen} {chosen === 1 ? "footprint" : "footprints"}</Button>
            </div>
          </Card>
        </>
      )}
    </div>
  );
}
