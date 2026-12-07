"use client";
/** Mobile-first nameplate capture (390px is the primary design): photo, AI read, human review, save. */
import { useEffect, useRef, useState } from "react";
import { isAiNotConfigured, readNameplate } from "@/lib/api";
import { ErrorNotice } from "@/components/ui/error-notice";
import { JobProgress } from "@/components/ui/job-progress";
import {
  Button, Card, CardHeader, CatalogNo, EmptyState, Field, Input, PageHeader, Skeleton, Table, Td, Th, cx,
} from "@/components/ui/primitives";
import { resolveMachine, TargetFields, useTargetPicker } from "@/features/ingest/target-picker";
import { AiLabel, BIG_TAP, CameraIcon, CheckIcon, Notice } from "@/features/ingest/ui";
import type { JobState, NameplateProposal } from "@/lib/types";
import {
  addCapture, displayCatalog, draftFrom, FIELDS, fieldFlag, imageProblem, loadCaptures, pct, saveCaptures,
  type Draft, type SavedCapture,
} from "./logic";

const TIPS = [
  { title: "Fill the frame", body: "Get close so the label fills most of the photo." },
  { title: "Avoid glare", body: "Tilt the phone or shade the plate so no reflection covers the text." },
  { title: "Hold steady", body: "Tap to focus and keep the text sharp. Daylight or a torch helps." },
];

function session(): Storage | null {
  try { return typeof window !== "undefined" ? window.sessionStorage : null; } catch { return null; }
}

export function CaptureView({ initialPlantId, initialLineId }: { initialPlantId?: string; initialLineId?: string }) {
  const camera = useRef<HTMLInputElement>(null);
  const library = useRef<HTMLInputElement>(null);
  const picker = useTargetPicker({ plantId: initialPlantId ?? "", lineId: initialLineId ?? "" });
  const [busy, setBusy] = useState(false);
  const [saving, setSaving] = useState(false);
  const [job, setJob] = useState<JobState | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [notConfigured, setNotConfigured] = useState(false);
  const [proposal, setProposal] = useState<NameplateProposal | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [saved, setSaved] = useState<SavedCapture[] | null>(null);
  const [lastSaved, setLastSaved] = useState<SavedCapture | null>(null);

  useEffect(() => {
    // sessionStorage is only readable on the client, so load saved captures after mount.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setSaved(loadCaptures(session()));
  }, []);

  async function handle(file: File | undefined) {
    if (!file) return;
    setError(null); setNotConfigured(false); setLastSaved(null);
    const problem = imageProblem(file);
    if (problem) return setError(problem);
    if (preview) URL.revokeObjectURL(preview);
    setPreview(URL.createObjectURL(file));
    setBusy(true); setJob(null); setProposal(null);
    try {
      const p = await readNameplate(file, undefined, { onState: setJob });
      setProposal(p);
      setDraft(draftFrom(p));
    } catch (e) {
      setProposal(null);
      if (isAiNotConfigured(e)) setNotConfigured(true);
      else setError(e);
    } finally {
      setBusy(false);
      if (camera.current) camera.current.value = "";
      if (library.current) library.current.value = "";
    }
  }

  function retake() {
    setProposal(null); setDraft(null); setJob(null); setError(null);
    if (preview) URL.revokeObjectURL(preview);
    setPreview(null);
  }

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!draft) return;
    setSaving(true); setError(null);
    try {
      const machine = await resolveMachine(picker.resolved, displayCatalog(draft) || "New machine");
      if (!machine) throw new Error("Pick a machine to save to.");
      const next = addCapture(saved ?? [], { machineId: machine.id, machineName: machine.name, savedAt: new Date().toISOString(), fields: draft });
      saveCaptures(session(), next);
      setSaved(next);
      setLastSaved(next[0]);
      picker.reloadMachines();
      retake();
    } catch (err) {
      setError(err);
    } finally {
      setSaving(false);
    }
  }

  const reviewing = proposal && draft;

  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <PageHeader title="Capture nameplate" description="Photograph a part's nameplate. AI reads the label; you check every field before saving it to a machine." />

      {lastSaved && (
        <div role="status" className="flex items-start gap-2 rounded-md border border-success/30 bg-success-soft px-3 py-2 text-sm text-ink">
          <span className="mt-0.5 text-success"><CheckIcon className="size-4" /></span>
          <span>Saved <CatalogNo>{displayCatalog(lastSaved.fields) || "part"}</CatalogNo> to {lastSaved.machineName}. Take the next photo when ready.</span>
        </div>
      )}

      {!reviewing && !busy && (
        <Card>
          <div className="space-y-4 px-4 py-4">
            <ol className="space-y-3" aria-label="Shot guide">
              {TIPS.map((t, i) => (
                <li key={t.title} className="flex gap-3">
                  <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-surface-sunken text-xs font-semibold tabular-nums text-ink-muted">{i + 1}</span>
                  <span>
                    <span className="block text-sm font-semibold text-ink">{t.title}</span>
                    <span className="block text-sm text-ink-muted">{t.body}</span>
                  </span>
                </li>
              ))}
            </ol>
            <div className="space-y-2">
              <label className={cx(BIG_TAP, "border-transparent bg-accent text-accent-ink hover:bg-accent-strong hover:text-white")}>
                <CameraIcon />
                Take photo
                <input ref={camera} type="file" accept="image/*" capture="environment" aria-label="Nameplate photo" className="sr-only"
                  onChange={(e) => handle(e.target.files?.[0])} />
              </label>
              <label className={cx(BIG_TAP, "min-h-12 border-line-strong bg-surface text-sm text-ink hover:bg-surface-sunken")}>
                Choose from photos
                <input ref={library} type="file" accept="image/jpeg,image/png,image/webp" aria-label="Nameplate image from library" className="sr-only"
                  onChange={(e) => handle(e.target.files?.[0])} />
              </label>
              <p className="text-center text-xs text-ink-faint">JPEG, PNG or WebP up to 10 MB.</p>
            </div>
          </div>
        </Card>
      )}

      {error != null && <ErrorNotice error={error} />}
      {notConfigured && (
        <Notice tone="neutral" title="AI not configured">Nameplate reading needs an AI provider on the server. Ask your admin to set one up, or add the part from a PLC project file instead.</Notice>
      )}

      {busy && (
        <Card aria-busy="true">
          <div className="space-y-3 px-4 py-4">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            {preview && <img src={preview} alt="Nameplate being read" className="max-h-56 w-full rounded-md border border-line object-contain" />}
            <p className="text-sm font-medium text-ink">Reading nameplate…</p>
            <JobProgress state={job} />
            <div className="space-y-2">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-11 w-full" />)}</div>
          </div>
        </Card>
      )}

      {reviewing && (
        <form onSubmit={save} className="space-y-4">
          <Card>
            <div className="space-y-2 border-b border-line px-4 py-3">
              <AiLabel />
              <p className="text-sm text-ink-muted">
                {proposal.overall_confidence != null && <>Overall confidence <span className="font-semibold tabular-nums text-ink">{pct(proposal.overall_confidence)}</span> · </>}
                Source: {preview ? <a href={preview} target="_blank" rel="noreferrer" className="font-medium text-accent-strong underline underline-offset-2">your photo</a> : "your photo"}
              </p>
              <p className="text-xs text-ink-muted">Check each field against the plate. This is a reading of the label, not a compatibility or safety decision.</p>
            </div>
            <div className="space-y-4 px-4 py-4">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              {preview && <img src={preview} alt="Uploaded nameplate" className="max-h-56 w-full rounded-md border border-line object-contain md:max-w-sm" />}
              <div className="grid gap-3 md:grid-cols-2">
                {FIELDS.map(({ key, label, mono }) => {
                  const flag = fieldFlag(proposal, key);
                  const c = pct(proposal.confidence[key]);
                  return (
                    <Field key={key} label={
                      <span className="flex items-center justify-between gap-2">
                        <span>{label}</span>
                        {flag === "low" && <span className="font-semibold text-accent-strong">Low confidence {c}</span>}
                        {flag === "ok" && <span className="font-normal tabular-nums text-ink-faint">{c}</span>}
                        {flag === "unreadable" && <span className="font-normal text-ink-faint">Unreadable</span>}
                      </span>
                    }>
                      <Input
                        value={draft[key]} onChange={(e) => setDraft((d) => (d ? { ...d, [key]: e.target.value } : d))}
                        aria-invalid={flag === "low" || undefined}
                        placeholder={flag === "unreadable" ? "Not readable, type it in" : undefined}
                        className={cx("h-11", mono && "font-mono", flag === "low" && "border-accent! bg-accent-soft!")}
                      />
                    </Field>
                  );
                })}
              </div>
              {proposal.notes.length > 0 && (
                <ul className="list-disc space-y-0.5 pl-5 text-xs text-ink-muted">{proposal.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>
              )}
            </div>
          </Card>

          <Card>
            <CardHeader title="Save to a machine" subtitle="Adds the part to this machine's record in Racklore. Nothing is sent to the PLC." />
            <div className="px-4 py-3"><TargetFields picker={picker} newNameHint="Name the machine this part sits in." /></div>
          </Card>

          <div className="sticky bottom-0 z-10 -mx-4 flex gap-2 border-t border-line bg-surface px-4 py-3 shadow-pop md:static md:mx-0 md:justify-end md:border-0 md:bg-transparent md:p-0 md:shadow-none">
            <Button onClick={retake} className="h-12 flex-1 md:h-10 md:flex-none">Retake</Button>
            <Button type="submit" variant="primary" disabled={saving || !picker.ready || picker.resolved.mode === "preview"} className="h-12 flex-[2] text-base md:h-10 md:flex-none md:text-sm">
              {saving ? "Saving…" : "Save to machine"}
            </Button>
          </div>
        </form>
      )}

      <SavedList saved={saved} />
    </div>
  );
}

function SavedList({ saved }: { saved: SavedCapture[] | null }) {
  return (
    <section aria-labelledby="saved-title" className="space-y-2">
      <div className="flex items-baseline justify-between gap-2">
        <h2 id="saved-title" className="text-sm font-semibold text-ink">Saved this session{saved?.length ? ` (${saved.length})` : ""}</h2>
        <span className="text-xs text-ink-faint">Kept on this device for now</span>
      </div>
      {saved == null ? (
        <div className="space-y-2" aria-busy="true">{[0, 1].map((i) => <Skeleton key={i} className="h-14 w-full" />)}</div>
      ) : saved.length === 0 ? (
        <EmptyState title="No nameplates saved yet" body="Each part you photograph and check lands here, with the machine you saved it to." />
      ) : (
        <>
          <ul className="space-y-2 md:hidden">
            {saved.map((s) => (
              <li key={s.id} className="rounded-lg border border-line bg-surface px-3 py-2.5">
                <div className="flex items-center justify-between gap-2">
                  <CatalogNo>{displayCatalog(s.fields) || "—"}</CatalogNo>
                  <span className="text-xs text-ink-muted">{s.machineName}</span>
                </div>
                <p className="mt-0.5 text-xs text-ink-muted">
                  {s.fields.manufacturer || "Unknown manufacturer"}{s.fields.series ? ` · Series ${s.fields.series}` : ""}
                  {s.fields.serial_number ? <> · SN <span className="font-mono">{s.fields.serial_number}</span></> : null}
                </p>
              </li>
            ))}
          </ul>
          <div className="hidden md:block">
            <Table>
              <thead><tr><Th>Catalog number</Th><Th>Series</Th><Th>Serial number</Th><Th>Manufacturer</Th><Th>Machine</Th></tr></thead>
              <tbody>
                {saved.map((s) => (
                  <tr key={s.id}>
                    <Td><CatalogNo>{displayCatalog(s.fields) || "—"}</CatalogNo></Td>
                    <Td className="font-mono text-[13px]">{s.fields.series || "—"}</Td>
                    <Td className="font-mono text-[13px]">{s.fields.serial_number || "—"}</Td>
                    <Td>{s.fields.manufacturer || "—"}</Td>
                    <Td className="text-ink-muted">{s.machineName}</Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </div>
        </>
      )}
    </section>
  );
}
