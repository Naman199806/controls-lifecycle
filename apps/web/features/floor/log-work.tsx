"use client";
/** Log work at the machine with gloves on: big buttons for a note, a voice note (the browser turns speech into
 *  text, as voice mode does), a photo with a caption, parts used and time on the job. Saving queues the entry on
 *  this device first, so it is never lost without signal. Parts used decrement nothing: a person reviews them. */
import { useEffect, useRef, useState } from "react";
import { canRecognize, listen, type Listening } from "@/features/voice/speech";
import { cachedCard } from "./idb";
import { durationLabel, makeLog, minutesBetween, newId } from "./logic";
import type { PartUsed } from "./types";
import { BigButton } from "./ui";
import { loadStarted, setStarted, useFloorSync } from "./use-floor-sync";

const QUICK_MINUTES = [15, 30, 60, 120];

export function LogWork({ machineId, machineName, tagId, onDone }: { machineId: string; machineName: string; tagId?: string | null; onDone: () => void }) {
  const sync = useFloorSync();
  const [note, setNote] = useState("");
  const [voice, setVoice] = useState("");
  const [listening, setListening] = useState<Listening | null>(null);
  const [voiceError, setVoiceError] = useState<string | null>(null);
  const [photo, setPhoto] = useState<{ blob: Blob; url: string } | null>(null);
  const [caption, setCaption] = useState("");
  const [parts, setParts] = useState<PartUsed[]>([]);
  const [known, setKnown] = useState<string[]>([]);
  const [started, setStartedAt] = useState<string | null>(null);
  const [minutes, setMinutes] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const s = loadStarted()[machineId] ?? null;
    // localStorage and IndexedDB are only readable after mount.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setStartedAt(s);
    if (s) setMinutes(minutesBetween(s, new Date()));
    void cachedCard(machineId).then((c) => setKnown(c?.card.spares.map((p) => p.raw_catalog_number) ?? []));
  }, [machineId]);

  useEffect(() => () => { if (photo) URL.revokeObjectURL(photo.url); }, [photo]);

  const talk = () => {
    if (listening) { listening.stop(); setListening(null); return; }
    setVoiceError(null);
    const l = listen(navigator.language || "en-US", {
      onPartial: (t) => setVoice(t),
      onFinal: (t) => { setVoice(t); setListening(null); },
      onError: (code) => { setVoiceError(code === "not-allowed" ? "The microphone is blocked for this site." : "Could not hear that. Try again or type it."); setListening(null); },
    });
    setListening(l);
  };

  const pickPhoto = (f: File | undefined) => {
    if (!f) return;
    if (!/^image\/(png|jpeg|webp)$/.test(f.type)) { setError("The photo must be a PNG, JPEG or WebP image."); return; }
    if (f.size > 10 * 1024 * 1024) { setError("The photo is larger than 10 MB."); return; }
    setError(null);
    setPhoto({ blob: f, url: URL.createObjectURL(f) });
  };

  const save = async () => {
    setError(null);
    const photoId = photo ? newId() : null;
    let log;
    try {
      log = makeLog({ machineId, tagId, note, voiceText: voice, photoId, caption, parts, minutes, startedAt: started });
    } catch (e) {
      setError((e as Error).message);
      return;
    }
    setSaving(true);
    await sync.add({ log, photoId: photoId ?? undefined, queuedAt: new Date().toISOString(), status: "waiting" }, photo?.blob);
    setStarted(machineId, null);
    setSaving(false);
    onDone();
  };

  const field = "w-full rounded-lg border-2 border-ink/60 bg-surface px-3 py-2.5 text-base text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none";

  return (
    <div className="space-y-4" data-testid="log-work">
      <header>
        <p className="text-sm font-medium text-ink-muted">Log work</p>
        <h1 className="text-2xl font-bold text-ink">{machineName}</h1>
      </header>

      <div className="grid gap-4 md:grid-cols-2">
        <label className="block">
          <span className="mb-1 block text-base font-semibold text-ink">What did you do?</span>
          <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={4} maxLength={4000} className={field}
            placeholder="Replaced the prox switch on the infeed, tested 10 cycles" />
        </label>

        <div className="space-y-2">
          <span className="block text-base font-semibold text-ink">Voice note</span>
          {canRecognize() ? (
            <BigButton tone={listening ? "danger" : "secondary"} onClick={talk} className="w-full" aria-pressed={!!listening}>
              {listening ? "Stop recording" : "Record a voice note"}
            </BigButton>
          ) : <p className="text-sm text-ink-muted">Speech is not available in this browser: type in the note instead.</p>}
          {voiceError && <p role="alert" className="text-sm font-semibold text-danger">{voiceError}</p>}
          {(voice || listening) && (
            <textarea aria-label="Voice note text" value={voice} onChange={(e) => setVoice(e.target.value)} rows={2} className={field} />
          )}
        </div>

        <div className="space-y-2">
          <span className="block text-base font-semibold text-ink">Photo</span>
          <input ref={fileRef} type="file" accept="image/png,image/jpeg,image/webp" capture="environment" className="sr-only"
            aria-label="Take or choose a photo" onChange={(e) => pickPhoto(e.target.files?.[0])} />
          {photo ? (
            <div className="space-y-2">
              {/* eslint-disable-next-line @next/next/no-img-element -- a local blob, not an optimisable asset */}
              <img src={photo.url} alt="Photo to attach" className="max-h-48 rounded-lg border-2 border-ink/50 object-contain" />
              <input value={caption} onChange={(e) => setCaption(e.target.value)} maxLength={500} placeholder="Caption (what does it show?)"
                aria-label="Photo caption" className={field} />
              <BigButton onClick={() => { setPhoto(null); setCaption(""); if (fileRef.current) fileRef.current.value = ""; }}>Remove photo</BigButton>
            </div>
          ) : <BigButton onClick={() => fileRef.current?.click()} className="w-full">Take a photo</BigButton>}
        </div>

        <div className="space-y-2">
          <span className="block text-base font-semibold text-ink">Parts used</span>
          <p className="text-sm text-ink-muted">Nothing is taken off the stock count: a person checks it first.</p>
          {parts.map((p, i) => (
            <div key={i} className="flex gap-2">
              <input aria-label={`Part ${i + 1} catalog number`} value={p.catalog_number} list="floor-known-parts"
                onChange={(e) => setParts(parts.map((x, j) => (j === i ? { ...x, catalog_number: e.target.value } : x)))}
                className={`${field} font-mono`} placeholder="1756-OB16E" />
              <input aria-label={`Part ${i + 1} quantity`} type="number" min={1} max={1000} value={p.quantity}
                onChange={(e) => setParts(parts.map((x, j) => (j === i ? { ...x, quantity: Number(e.target.value) || 1 } : x)))}
                className={`${field} w-24 tabular-nums`} />
              <BigButton aria-label={`Remove part ${i + 1}`} onClick={() => setParts(parts.filter((_, j) => j !== i))}>×</BigButton>
            </div>
          ))}
          <datalist id="floor-known-parts">{known.map((k) => <option key={k} value={k} />)}</datalist>
          <BigButton onClick={() => setParts([...parts, { catalog_number: known[0] ?? "", quantity: 1 }])} className="w-full">Add a part</BigButton>
        </div>

        <div className="space-y-2 md:col-span-2">
          <span className="block text-base font-semibold text-ink">Time on the job</span>
          {started && <p className="text-sm text-ink-muted">Started {new Date(started).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</p>}
          <div className="flex flex-wrap gap-2" role="group" aria-label="Time on the job">
            {[...(started ? [minutesBetween(started, new Date())] : []), ...QUICK_MINUTES].filter((v, i, a) => a.indexOf(v) === i).map((v) => (
              <BigButton key={v} tone={minutes === v ? "primary" : "secondary"} aria-pressed={minutes === v} onClick={() => setMinutes(minutes === v ? null : v)}>
                {durationLabel(v)}
              </BigButton>
            ))}
          </div>
        </div>
      </div>

      {error && <p role="alert" className="rounded-lg border-2 border-danger bg-danger-soft px-3 py-2 text-base font-semibold text-danger">{error}</p>}
      <div className="sticky bottom-0 -mx-4 grid grid-cols-2 gap-3 border-t-2 border-ink/30 bg-canvas px-4 py-3">
        <BigButton onClick={onDone}>Cancel</BigButton>
        <BigButton tone="primary" onClick={() => void save()} disabled={saving}>{saving ? "Saving…" : "Save log"}</BigButton>
      </div>
    </div>
  );
}
