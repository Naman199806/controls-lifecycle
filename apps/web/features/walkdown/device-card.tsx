"use client";
/** One device at a time: Confirm, Wrong part, Missing, nameplate photo, spares count, note. */
import { useEffect, useRef, useState } from "react";
import { isAiNotConfigured, readNameplate } from "@/lib/api";
import type { JobState, NameplateProposal, StoredDevice } from "@/lib/types";
import { ErrorNotice } from "@/components/ui/error-notice";
import { JobProgress } from "@/components/ui/job-progress";
import { Button, CatalogNo, Field, Input, cx } from "@/components/ui/primitives";
import { AiLabel, CameraIcon, Notice } from "@/features/ingest/ui";
import { imageProblem, pct } from "@/features/capture/logic";
import { STATE_LABEL, catalogDiffers, deviceState, type DeviceLatest } from "./logic";
import type { ObservationIn, ObservationKind } from "./types";
import { BigButton, SourceTag, StateBadge } from "./ui";
import { PartChip } from "@/components/parts/part-chip";

type Panel = null | "wrong" | "spares" | "note" | "photo";

export type Record_ = (kind: ObservationKind, fields?: Partial<ObservationIn>, opts?: { advance?: boolean }) => void;

function Stepper({ value, onChange }: { value: number; onChange: (n: number) => void }) {
  return (
    <div className="flex items-center gap-2">
      <Button aria-label="One less" className="size-12 text-xl md:size-10" onClick={() => onChange(Math.max(0, value - 1))}>−</Button>
      <Input aria-label="Spares on shelf" inputMode="numeric" className="h-12 w-20 text-center text-lg tabular-nums md:h-10"
        value={String(value)} onChange={(e) => onChange(Math.max(0, Math.min(100000, Number(e.target.value.replace(/\D/g, "")) || 0)))} />
      <Button aria-label="One more" className="size-12 text-xl md:size-10" onClick={() => onChange(value + 1)}>+</Button>
    </div>
  );
}

export function DeviceCard({ stored, latest, position, onRecord }: {
  stored: StoredDevice;
  latest: DeviceLatest | undefined;
  position: string;
  onRecord: Record_;
}) {
  const d = stored.device;
  const state = deviceState(latest);
  const [panel, setPanel] = useState<Panel>(null);
  const [seen, setSeen] = useState("");
  const [spares, setSpares] = useState(latest?.spares ?? 0);
  const [note, setNote] = useState("");
  const [job, setJob] = useState<JobState | null>(null);
  const [reading, setReading] = useState(false);
  const [proposal, setProposal] = useState<NameplateProposal | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [aiOff, setAiOff] = useState(false);
  const camera = useRef<HTMLInputElement>(null);

  // A new device resets the panels.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setPanel(null); setSeen(""); setNote(""); setProposal(null); setError(null); setJob(null); setAiOff(false);
    setSpares(latest?.spares ?? 0);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stored.id]);

  const toggle = (p: Panel) => setPanel((cur) => (cur === p ? null : p));
  const lastSeen = latest?.check?.kind === "wrong_part" ? latest.check.seen_catalog_number : null;

  async function photo(file: File | undefined) {
    if (!file) return;
    setError(null); setProposal(null); setAiOff(false);
    const problem = imageProblem(file);
    if (problem) return setError(problem);
    setReading(true);
    try {
      setProposal(await readNameplate(file, d.catalog_number, { onState: setJob }));
    } catch (e) {
      if (isAiNotConfigured(e)) setAiOff(true); else setError(e);
    } finally {
      setReading(false);
      if (camera.current) camera.current.value = "";
    }
  }

  const aiCatalog = proposal?.catalog_number ?? proposal?.catalog_number_normalized ?? null;
  const aiConf = proposal ? proposal.confidence?.catalog_number ?? proposal.overall_confidence ?? null : null;

  return (
    <article aria-label={`Device ${d.name}`} className="rounded-lg border border-line bg-surface shadow-card">
      <div className="space-y-3 px-4 py-4">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <p className="text-xs text-ink-muted">{position}{d.slot != null ? ` · Slot ${d.slot}` : ""}</p>
            <h2 className="mt-0.5 truncate text-lg font-semibold text-ink">{d.name}</h2>
          </div>
          <StateBadge state={state} label={STATE_LABEL[state]} />
        </div>
        <div className="rounded-md bg-surface-sunken px-3 py-2">
          <SourceTag kind="plc" />
          <p className="mt-0.5 text-base"><PartChip catalog={d.raw_catalog_number} /></p>
          <p className="mt-0.5 text-xs text-ink-muted">
            {d.vendor || "Unknown vendor"}{d.firmware ? ` · Firmware ` : ""}{d.firmware && <span className="font-mono">{d.firmware}</span>}
            {d.address ? <> · <span className="font-mono">{d.address}</span></> : null}
          </p>
        </div>
        {lastSeen && (
          <div className="rounded-md border border-info/30 bg-info-soft px-3 py-2">
            <SourceTag kind="walkdown" />
            <p className="mt-0.5"><CatalogNo>{lastSeen}</CatalogNo></p>
          </div>
        )}
        {latest?.spares != null && <p className="text-xs text-ink-muted">Spares on shelf: <span className="font-medium tabular-nums text-ink">{latest.spares}</span></p>}
        {latest?.notes.length ? <p className="text-xs text-ink-muted">Note: <span className="text-ink">{latest.notes.at(-1)}</span></p> : null}
      </div>

      <div className="space-y-2 border-t border-line px-4 py-3">
        <BigButton tone="primary" onClick={() => onRecord("confirm", { device_id: stored.id }, { advance: true })}>
          Confirm
        </BigButton>
        <div className="grid grid-cols-2 gap-2">
          <BigButton tone="warn" aria-expanded={panel === "wrong"} onClick={() => toggle("wrong")}>Wrong part</BigButton>
          <BigButton tone="danger" onClick={() => onRecord("missing", { device_id: stored.id }, { advance: true })}>Missing</BigButton>
        </div>

        {panel === "wrong" && (
          <form className="space-y-2 rounded-md border border-line bg-surface-sunken p-3" onSubmit={(e) => {
            e.preventDefault();
            if (!seen.trim()) return;
            onRecord("wrong_part", { device_id: stored.id, seen_catalog_number: seen.trim() }, { advance: true });
          }}>
            <Field label="Catalog number you see" hint="Type it as printed on the part, series included (for example 1756-IB16/B).">
              <Input autoFocus autoCapitalize="characters" autoComplete="off" spellCheck={false} className="h-12 font-mono md:h-10"
                value={seen} onChange={(e) => setSeen(e.target.value)} />
            </Field>
            {seen.trim() && !catalogDiffers(d.raw_catalog_number, seen) && (
              <p className="text-xs text-ink-muted">That matches the PLC file. Use Confirm instead if the part is the same.</p>
            )}
            <Button type="submit" variant="primary" className="w-full" disabled={!seen.trim()}>Save wrong part</Button>
          </form>
        )}

        <div className="grid grid-cols-3 gap-2 pt-1">
          {([["photo", "Nameplate"], ["spares", "Spares"], ["note", "Note"]] as const).map(([p, label]) => (
            <button key={p} type="button" aria-expanded={panel === p} onClick={() => toggle(p)}
              className={cx("min-h-12 rounded-md border px-2 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent",
                panel === p ? "border-accent bg-accent-soft text-accent-strong" : "border-line-strong bg-surface text-ink hover:bg-surface-sunken")}>
              {label}
            </button>
          ))}
        </div>

        {panel === "photo" && (
          <div className="space-y-3 rounded-md border border-line bg-surface-sunken p-3">
            <label className="flex min-h-12 cursor-pointer items-center justify-center gap-2 rounded-md border border-line-strong bg-surface px-3 text-sm font-semibold text-ink hover:bg-surface-sunken focus-within:outline-2 focus-within:outline-accent">
              <CameraIcon className="size-5" />
              {proposal ? "Take another photo" : "Add nameplate photo"}
              <input ref={camera} type="file" accept="image/jpeg,image/png,image/webp" capture="environment" className="sr-only"
                onChange={(e) => photo(e.target.files?.[0])} />
            </label>
            {reading && <JobProgress state={job} />}
            {aiOff && <Notice tone="neutral" title="AI reading is not set up">Type the catalog number with Wrong part instead.</Notice>}
            {error ? <ErrorNotice error={error} /> : null}
            {proposal && (
              <div className="space-y-2 rounded-md border border-accent/40 bg-surface p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <AiLabel />
                  {aiConf != null && <span className="text-xs tabular-nums text-ink-muted">Confidence {pct(aiConf)}</span>}
                </div>
                <p className="text-sm text-ink-muted">Read from the photo: <CatalogNo>{aiCatalog ?? "unreadable"}</CatalogNo>
                  {proposal.manufacturer ? ` · ${proposal.manufacturer}` : ""}</p>
                <p className="text-xs text-ink-faint">Source: nameplate extractor on your photo. Check it against the label before saving.</p>
                <div className="grid grid-cols-2 gap-2">
                  <Button variant="primary" disabled={!aiCatalog} onClick={() => {
                    onRecord("nameplate", { device_id: stored.id, seen_catalog_number: aiCatalog, origin: "nameplate_ai", confidence: aiConf });
                    setProposal(null); setPanel(null);
                  }}>Save AI reading</Button>
                  <Button onClick={() => { setProposal(null); setSeen(aiCatalog ?? ""); setPanel("wrong"); }}>Edit as wrong part</Button>
                </div>
              </div>
            )}
          </div>
        )}

        {panel === "spares" && (
          <div className="flex flex-wrap items-end justify-between gap-3 rounded-md border border-line bg-surface-sunken p-3">
            <div>
              <p className="mb-1 text-xs font-medium text-ink">Spares on shelf</p>
              <Stepper value={spares} onChange={setSpares} />
            </div>
            <Button variant="primary" onClick={() => { onRecord("spares", { device_id: stored.id, spares_on_shelf: spares }); setPanel(null); }}>Save count</Button>
          </div>
        )}

        {panel === "note" && (
          <form className="space-y-2 rounded-md border border-line bg-surface-sunken p-3" onSubmit={(e) => {
            e.preventDefault();
            if (!note.trim()) return;
            onRecord("note", { device_id: stored.id, note: note.trim() });
            setNote(""); setPanel(null);
          }}>
            <Field label="Note">
              <textarea value={note} maxLength={2000} rows={3} onChange={(e) => setNote(e.target.value)}
                className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink focus:border-accent focus:outline-none" />
            </Field>
            <Button type="submit" variant="primary" className="w-full" disabled={!note.trim()}>Save note</Button>
          </form>
        )}
      </div>
    </article>
  );
}
