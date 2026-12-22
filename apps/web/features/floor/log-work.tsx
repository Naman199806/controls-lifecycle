"use client";
/** Log work at the machine with gloves on: big buttons for a note, a voice note (the browser turns speech into
 *  text, as voice mode does), a photo with a caption, parts used and time on the job. Saving queues the entry on
 *  this device first, so it is never lost without signal. Parts used decrement nothing: a person reviews them. */
import { useEffect, useRef, useState } from "react";
import { canRecognize, listen, type Listening } from "@/features/voice/speech";
import { intlTag } from "@/lib/i18n";
import { useT } from "@/lib/i18n/use-locale";
import { composeNote, draftKey, readDraft, writeDraft } from "./fault-logic";
import { cachedCard } from "./idb";
import { EmptyLogError, durationLabel, makeLog, minutesBetween, newId } from "./logic";
import type { PartUsed } from "./types";
import { BigButton } from "./ui";
import { loadStarted, setStarted, useFloorSync } from "./use-floor-sync";

const QUICK_MINUTES = [15, 30, 60, 120];

export interface OpenStop { title: string; startedAt: string }

export function LogWork({ machineId, machineName, tagId, faultCode = null, steps = [], openStop = null, onDone }: {
  machineId: string; machineName: string; tagId?: string | null; onDone: () => void;
  faultCode?: string | null; steps?: string[]; openStop?: OpenStop | null;   // log the fix for a fault (brief 177)
}) {
  const { t, locale } = useT();
  const sync = useFloorSync();
  const [note, setNote] = useState("");
  const [voice, setVoice] = useState("");
  const [listening, setListening] = useState<Listening | null>(null);
  const [voiceError, setVoiceError] = useState<string | null>(null);   // a catalog key
  const [photo, setPhoto] = useState<{ blob: Blob; url: string } | null>(null);
  const [caption, setCaption] = useState("");
  const [parts, setParts] = useState<PartUsed[]>([]);
  const [known, setKnown] = useState<string[]>([]);
  const [started, setStartedAt] = useState<string | null>(null);
  const [minutes, setMinutes] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);   // a catalog key, or raw text from makeLog
  const [saving, setSaving] = useState(false);
  const [picked, setPicked] = useState<string[]>([]);          // steps tapped as "what was done"
  const [restored, setRestored] = useState(false);
  const dKey = draftKey(machineId, faultCode);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const s = loadStarted()[machineId] ?? null;
    // localStorage and IndexedDB are only readable after mount.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setStartedAt(s);
    if (s) setMinutes(minutesBetween(s, new Date()));
    void cachedCard(machineId).then((c) => setKnown(c?.card.spares.map((p) => p.raw_catalog_number) ?? []));
  }, [machineId]);

  // A draft survives leaving the page, a reload or a dropped network: it is kept on this phone until saved.
  useEffect(() => {
    const d = readDraft(window.localStorage, dKey);
    /* eslint-disable react-hooks/set-state-in-effect */
    if (d) { setNote(d.note); setPicked(d.steps); setParts(d.parts); if (d.minutes != null) setMinutes(d.minutes); }
    setRestored(true);
    /* eslint-enable react-hooks/set-state-in-effect */
  }, [dKey]);
  useEffect(() => {
    if (restored) writeDraft(window.localStorage, dKey, { note, steps: picked, parts, minutes });
  }, [restored, dKey, note, picked, parts, minutes]);

  useEffect(() => () => { if (photo) URL.revokeObjectURL(photo.url); }, [photo]);

  const talk = () => {
    if (listening) { listening.stop(); setListening(null); return; }
    setVoiceError(null);
    const l = listen(locale === "es" && !/^es\b/i.test(navigator.language) ? "es-US" : navigator.language || "en-US", {
      onPartial: (t) => setVoice(t),
      onFinal: (t) => { setVoice(t); setListening(null); },
      onError: (code) => { setVoiceError(code === "not-allowed" ? "floor.voice_blocked" : "floor.voice_failed"); setListening(null); },
    });
    setListening(l);
  };

  const pickPhoto = (f: File | undefined) => {
    if (!f) return;
    if (!/^image\/(png|jpeg|webp)$/.test(f.type)) { setError("floor.photo_type_error"); return; }
    if (f.size > 10 * 1024 * 1024) { setError("floor.photo_size_error"); return; }
    setError(null);
    setPhoto({ blob: f, url: URL.createObjectURL(f) });
  };

  const save = async () => {
    setError(null);
    const photoId = photo ? newId() : null;
    let log;
    try {
      log = makeLog({ machineId, tagId, note: [faultCode ? t("card.fault_note", { code: faultCode }) : "", composeNote({ note, steps: picked })].filter(Boolean).join(": "), voiceText: voice, photoId, caption, parts, minutes,
        startedAt: started ?? openStop?.startedAt ?? null });   // an open stop: its end time is the moment of this log
    } catch (e) {
      setError(e instanceof EmptyLogError ? "floor.empty_log" : (e as Error).message);
      return;
    }
    setSaving(true);
    await sync.add({ log, photoId: photoId ?? undefined, queuedAt: new Date().toISOString(), status: "waiting" }, photo?.blob);
    setStarted(machineId, null);
    writeDraft(window.localStorage, dKey, { note: "", steps: [], parts: [], minutes: null });
    setSaving(false);
    onDone();
  };

  const field = "w-full rounded-lg border-2 border-ink/60 bg-surface px-3 py-2.5 text-base text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none";

  return (
    <div className="space-y-4" data-testid="log-work">
      <header>
        <p className="text-sm font-medium text-ink-muted">{t("floor.log_work")}</p>
        <h1 className="text-2xl font-bold text-ink">{machineName}</h1>
      </header>

      {faultCode && (
        <p className="rounded-lg border-2 border-ink/50 bg-surface px-3 py-2 text-base text-ink" data-testid="fix-for">
          {openStop ? t("card.fix_for_stop", { code: faultCode, title: openStop.title }) : t("card.fix_for", { code: faultCode })}
        </p>
      )}
      {steps.length > 0 && (
        <div className="space-y-2" role="group" aria-label={t("card.what_done")}>
          <span className="block text-base font-semibold text-ink">{t("card.tap_steps")}</span>
          {steps.map((st) => {
            const on = picked.includes(st);
            return (
              <BigButton key={st} tone={on ? "primary" : "secondary"} aria-pressed={on} className="min-h-14 w-full justify-start text-left"
                onClick={() => setPicked(on ? picked.filter((x) => x !== st) : [...picked, st])}>
                {on ? "✓ " : ""}{st}
              </BigButton>
            );
          })}
        </div>
      )}

      <div className="grid gap-4 md:grid-cols-2">
        <label className="block">
          <span className="mb-1 block text-base font-semibold text-ink">{t("floor.what_did_you_do")}</span>
          <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={4} maxLength={4000} className={field}
            placeholder={t("floor.note_placeholder")} />
        </label>

        <div className="space-y-2">
          <span className="block text-base font-semibold text-ink">{t("floor.voice_note")}</span>
          {canRecognize() ? (
            <BigButton tone={listening ? "danger" : "secondary"} onClick={talk} className="w-full" aria-pressed={!!listening}>
              {listening ? t("floor.voice_stop") : t("floor.voice_record")}
            </BigButton>
          ) : <p className="text-sm text-ink-muted">{t("floor.voice_unavailable")}</p>}
          {voiceError && <p role="alert" className="text-sm font-semibold text-danger">{t(voiceError)}</p>}
          {(voice || listening) && (
            <textarea aria-label={t("floor.voice_text_aria")} value={voice} onChange={(e) => setVoice(e.target.value)} rows={2} className={field} />
          )}
        </div>

        <div className="space-y-2">
          <span className="block text-base font-semibold text-ink">{t("floor.photo")}</span>
          <input ref={fileRef} type="file" accept="image/png,image/jpeg,image/webp" capture="environment" className="sr-only"
            aria-label={t("floor.photo_pick_aria")} onChange={(e) => pickPhoto(e.target.files?.[0])} />
          {photo ? (
            <div className="space-y-2">
              {/* eslint-disable-next-line @next/next/no-img-element -- a local blob, not an optimisable asset */}
              <img src={photo.url} alt={t("floor.photo_alt")} className="max-h-48 rounded-lg border-2 border-ink/50 object-contain" />
              <input value={caption} onChange={(e) => setCaption(e.target.value)} maxLength={500} placeholder={t("floor.caption_placeholder")}
                aria-label={t("floor.caption_aria")} className={field} />
              <BigButton onClick={() => { setPhoto(null); setCaption(""); if (fileRef.current) fileRef.current.value = ""; }}>{t("floor.photo_remove")}</BigButton>
            </div>
          ) : <BigButton onClick={() => fileRef.current?.click()} className="w-full">{t("floor.photo_take")}</BigButton>}
        </div>

        <div className="space-y-2">
          <span className="block text-base font-semibold text-ink">{t("floor.parts_used")}</span>
          <p className="text-sm text-ink-muted">{t("floor.parts_note")}</p>
          {parts.map((p, i) => (
            <div key={i} className="flex gap-2">
              <input aria-label={t("floor.part_catalog_aria", { n: i + 1 })} value={p.catalog_number} list="floor-known-parts"
                onChange={(e) => setParts(parts.map((x, j) => (j === i ? { ...x, catalog_number: e.target.value } : x)))}
                className={`${field} font-mono`} placeholder={t("floor.part_example")} />
              <input aria-label={t("floor.part_qty_aria", { n: i + 1 })} type="number" min={1} max={1000} value={p.quantity}
                onChange={(e) => setParts(parts.map((x, j) => (j === i ? { ...x, quantity: Number(e.target.value) || 1 } : x)))}
                className={`${field} w-24 tabular-nums`} />
              <BigButton aria-label={t("floor.part_remove_aria", { n: i + 1 })} onClick={() => setParts(parts.filter((_, j) => j !== i))}>×</BigButton>
            </div>
          ))}
          <datalist id="floor-known-parts">{known.map((k) => <option key={k} value={k} />)}</datalist>
          <BigButton onClick={() => setParts([...parts, { catalog_number: known[0] ?? "", quantity: 1 }])} className="w-full">{t("floor.part_add")}</BigButton>
        </div>

        <div className="space-y-2 md:col-span-2">
          <span className="block text-base font-semibold text-ink">{t("floor.time_on_job")}</span>
          {started && <p className="text-sm text-ink-muted">{t("floor.started_at", { time: new Date(started).toLocaleTimeString(intlTag(locale), { hour: "2-digit", minute: "2-digit" }) })}</p>}
          <div className="flex flex-wrap gap-2" role="group" aria-label={t("floor.time_on_job")}>
            {[...(started ? [minutesBetween(started, new Date())] : []), ...QUICK_MINUTES].filter((v, i, a) => a.indexOf(v) === i).map((v) => (
              <BigButton key={v} tone={minutes === v ? "primary" : "secondary"} aria-pressed={minutes === v} onClick={() => setMinutes(minutes === v ? null : v)}>
                {durationLabel(v)}
              </BigButton>
            ))}
          </div>
        </div>
      </div>

      {error && <p role="alert" className="rounded-lg border-2 border-danger bg-danger-soft px-3 py-2 text-base font-semibold text-danger">{error.startsWith("floor.") ? t(error) : error}</p>}
      <div className="sticky bottom-0 -mx-4 grid grid-cols-2 gap-3 border-t-2 border-ink/30 bg-canvas px-4 py-3">
        <BigButton onClick={onDone}>{t("floor.cancel")}</BigButton>
        <BigButton tone="primary" onClick={() => void save()} disabled={saving}>{saving ? t("floor.saving") : t("floor.save_log")}</BigButton>
      </div>
    </div>
  );
}
