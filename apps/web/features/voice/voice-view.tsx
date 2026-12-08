"use client";
/** Phone-first voice mode for one line (brief 96). Push to talk (or type), the server understands and answers in
 *  the person's language; anything that changes data comes back as a confirm card that is read aloud and saved
 *  only on Confirm (tap, or say "confirm"). Speech recognition and synthesis run in the browser; no audio is sent
 *  or stored. Read-only toward the plant: the only writes are the incident events a person confirms. */
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Input, Select } from "@/components/ui/primitives";
import { API_CONFIGURED } from "@/lib/api";
import type { Machine } from "@/lib/types";
import { askVoice, sendConfirm } from "./api";
import { lineExamples, t, VOICE_LANGS } from "./i18n";
import { localeOf, spokenDecision } from "./logic";
import { mockExamples } from "./mock";
import { PushToTalk } from "./push-to-talk";
import { Heard, ReplyCard, type CardState } from "./reply-card";
import { listen, speak, stopSpeaking, type Listening } from "./speech";
import { useSpeechSupport, useVoiceLang } from "./use-voice-lang";
import type { MachineRef, VoiceLang, VoiceReply } from "./types";

interface Turn { id: number; heard: string; reply?: VoiceReply; error?: unknown; card?: CardState }

export function VoiceView({ lineId, lineName, plantName, machines }: {
  lineId: string; lineName: string; plantName: string; machines: Machine[];
}) {
  const [lang, chooseLang] = useVoiceLang();
  const support = useSpeechSupport();
  const [machineId, setMachineId] = useState<string>("");
  const [aloud, setAloud] = useState(true);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);
  const [listening, setListening] = useState(false);
  const [partial, setPartial] = useState("");
  const [typed, setTyped] = useState("");
  const [micError, setMicError] = useState(false);
  const rec = useRef<Listening | null>(null);
  const seq = useRef(0);
  const endRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => () => { rec.current?.abort(); stopSpeaking(); }, []);

  useEffect(() => {
    if (turns.length > 0 || partial) endRef.current?.scrollIntoView({ block: "end", behavior: "smooth" });
  }, [turns, partial]);

  const patch = (id: number, p: Partial<Turn>) => setTurns((ts) => ts.map((x) => (x.id === id ? { ...x, ...p } : x)));
  const pending = [...turns].reverse().find((x) => x.reply?.status === "confirm" && x.card === "pending");

  const say = useCallback((text: string, locale: string) => {
    if (aloud && support.speak) void speak(text, locale);
  }, [aloud, support.speak]);

  const decide = useCallback(async (turn: Turn, decision: "confirm" | "cancel") => {
    const card = turn.reply?.confirm;
    if (!card || !turn.reply) return;
    if (decision === "cancel") {
      patch(turn.id, { card: "cancelled" });
      say(t("cancelled", lang), turn.reply.speech_locale);
      return;
    }
    patch(turn.id, { card: "saving" });
    try {
      await sendConfirm(card);
      patch(turn.id, { card: "saved" });
      say(t("saved", lang), turn.reply.speech_locale);
    } catch (e) {
      patch(turn.id, { card: "failed", error: e });
    }
  }, [lang, say]);

  const submit = useCallback(async (raw: string, overrideMachine?: string) => {
    const text = raw.trim();
    if (!text) return;
    // "Confirm" / "cancel" said while a card waits answers that card; it is not a new request.
    const decision = spokenDecision(text);
    if (decision && pending) { await decide(pending, decision); return; }
    stopSpeaking();
    const id = ++seq.current;
    setTurns((ts) => [...ts, { id, heard: text }]);
    setBusy(true);
    try {
      const reply = await askVoice(lineId, { text, language: lang, machine_id: (overrideMachine ?? machineId) || null });
      patch(id, { reply, card: reply.status === "confirm" ? "pending" : undefined });
      say(reply.speak, reply.speech_locale);
    } catch (e) {
      patch(id, { error: e });
    } finally {
      setBusy(false);
    }
  }, [decide, lang, lineId, machineId, pending, say]);

  const start = () => {
    setMicError(false);
    setPartial("");
    stopSpeaking();
    const r = listen(localeOf(lang), {
      onPartial: setPartial,
      onFinal: (text) => { setListening(false); setPartial(""); rec.current = null; void submit(text); },
      onError: () => { setListening(false); setMicError(true); rec.current = null; },
    });
    if (r) { rec.current = r; setListening(true); } else setMicError(true);
  };
  const stop = () => { rec.current?.stop(); };

  const pick = (turn: Turn, m: MachineRef) => {
    setMachineId(m.id);
    void submit(turn.heard, m.id);
  };

  return (
    <div className="flex min-h-[calc(100dvh-8rem)] flex-col">
      <header className="mb-3 flex items-center justify-between gap-3">
        <div className="min-w-0">
          <p className="truncate text-xs font-medium uppercase tracking-wide text-ink-muted">{t("title", lang)} · {plantName}</p>
          <h1 className="truncate text-xl font-semibold text-ink">{lineName}</h1>
        </div>
        <Link href="/voice" className="inline-flex min-h-10 shrink-0 items-center rounded-md border border-line-strong bg-surface px-3 text-sm font-medium text-ink hover:bg-surface-sunken">
          {t("changeLine", lang)}
        </Link>
      </header>
      <div className="flex flex-wrap items-end gap-3 border-b border-line pb-3">
        <label className="min-w-[9rem] flex-1">
          <span className="mb-1 block text-xs font-medium text-ink">{t("language", lang)}</span>
          <Select value={lang} onChange={(e) => chooseLang(e.target.value as VoiceLang)} className="h-11 w-full">
            {VOICE_LANGS.map((l) => <option key={l.code} value={l.code}>{l.name}</option>)}
          </Select>
        </label>
        <label className="min-w-[9rem] flex-1">
          <span className="mb-1 block text-xs font-medium text-ink">{t("machine", lang)}</span>
          <Select value={machineId} onChange={(e) => setMachineId(e.target.value)} className="h-11 w-full">
            <option value="">{t("anyMachine", lang)}</option>
            {machines.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
          </Select>
        </label>
        <label className="flex min-h-11 items-center gap-2 text-sm text-ink">
          <input type="checkbox" className="size-5 accent-[var(--color-accent)]" checked={aloud}
            onChange={(e) => { setAloud(e.target.checked); if (!e.target.checked) stopSpeaking(); }} disabled={!support.speak} />
          {t("readAloud", lang)}
        </label>
        {!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}
      </div>

      <div className="flex-1 space-y-3 py-4" aria-label={t("history", lang)}>
        {turns.length === 0 && (
          <Examples disabled={busy} onPick={(q) => void submit(q)} lang={lang}
            items={API_CONFIGURED ? lineExamples(lang, machines[0]?.name ?? null) : mockExamples(lang).slice(0, 6)} />
        )}
        {turns.map((turn) => (
          <div key={turn.id} className="space-y-2">
            <Heard text={turn.heard} lang={lang} />
            {turn.reply && (
              <ReplyCard reply={turn.reply} lang={lang} cardState={turn.card}
                onConfirm={() => void decide(turn, "confirm")} onCancel={() => void decide(turn, "cancel")}
                onPick={(m) => pick(turn, m)} />
            )}
            {turn.error != null && <ErrorNotice error={turn.error} />}
          </div>
        ))}
        {listening && partial && <p className="text-right text-sm italic text-ink-muted">{partial}</p>}
        {busy && <p className="text-sm text-ink-muted" role="status">{t("working", lang)}</p>}
        <div ref={endRef} className="scroll-mb-72" />
      </div>

      <div className="sticky bottom-0 z-10 -mx-4 border-t border-line bg-canvas px-4 pb-3 pt-3 shadow-pop md:mx-0">
        <div className="flex flex-col items-center gap-3">
          {support.recognize ? (
            <PushToTalk listening={listening} busy={busy} label={t("tap", lang)} listeningLabel={t("listening", lang)}
              onStart={start} onStop={stop} />
          ) : (
            <p className="text-center text-sm text-ink-muted">{t("noSpeech", lang)}</p>
          )}
          {micError && <p className="text-center text-sm text-danger" role="alert">{t("micError", lang)}</p>}
          <form className="flex w-full max-w-xl gap-2" onSubmit={(e) => { e.preventDefault(); void submit(typed); setTyped(""); }}>
            <label className="sr-only" htmlFor="voice-typed">{t("typeInstead", lang)}</label>
            <Input id="voice-typed" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder={t("placeholder", lang)}
              className="h-12 flex-1 text-base md:h-11" autoComplete="off" maxLength={1000} />
            <Button type="submit" variant="secondary" className="h-12 px-4 md:h-11" disabled={busy || !typed.trim()}>{t("send", lang)}</Button>
          </form>
          <p className="text-center text-xs text-ink-faint">{t("privacy", lang)}</p>
        </div>
      </div>

      <details className="mt-2 rounded-lg border border-line bg-surface px-4 py-3">
        <summary className="cursor-pointer text-sm font-semibold text-ink">{t("tipsTitle", lang)}</summary>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-ink-muted">
          <li>{t("tip1", lang)}</li><li>{t("tip2", lang)}</li><li>{t("tip3", lang)}</li><li>{t("tip4", lang)}</li>
        </ul>
      </details>
      <p className="mt-3 text-xs text-ink-faint">
        <Link href={`/lines/${encodeURIComponent(lineId)}`} className="underline-offset-2 hover:underline">{t("lineHub", lang)}: {lineName}</Link>
      </p>
    </div>
  );
}

function Examples({ lang, items, onPick, disabled }: {
  lang: VoiceLang; items: string[]; onPick: (q: string) => void; disabled: boolean;
}) {
  return (
    <div className="rounded-lg border border-dashed border-line-strong bg-surface px-4 py-4">
      <p className="mb-2 text-sm font-semibold text-ink">{t("examples", lang)}</p>
      <div className="flex flex-wrap gap-2">
        {items.map((q) => (
          <button key={q} type="button" disabled={disabled} onClick={() => onPick(q)}
            className="min-h-10 rounded-md border border-line bg-surface-sunken px-3 py-2 text-left text-sm text-ink hover:border-line-strong disabled:opacity-50">
            {q}
          </button>
        ))}
      </div>
    </div>
  );
}
