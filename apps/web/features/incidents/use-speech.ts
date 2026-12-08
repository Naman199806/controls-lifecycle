"use client";
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";

/** The browser's own speech-to-text (Web Speech API) when it has one. Nothing is sent anywhere by this app;
 *  the browser decides how it recognises speech. Not available: the mic button is simply not shown. */
interface Recognition {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onend: (() => void) | null;
  onerror: (() => void) | null;
  start: () => void;
  stop: () => void;
}

type Ctor = new () => Recognition;

function recognitionCtor(): Ctor | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as { SpeechRecognition?: Ctor; webkitSpeechRecognition?: Ctor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

const noop = () => () => {};

export function useSpeech(onText: (text: string) => void) {
  const supported = useSyncExternalStore(noop, () => recognitionCtor() != null, () => false);
  const [listening, setListening] = useState(false);
  const rec = useRef<Recognition | null>(null);
  const cb = useRef(onText);
  useEffect(() => { cb.current = onText; });

  const stop = useCallback(() => { rec.current?.stop(); }, []);
  const start = useCallback(() => {
    const C = recognitionCtor();
    if (!C) return;
    const r = new C();
    r.lang = typeof navigator !== "undefined" ? navigator.language : "en-US";
    r.interimResults = false;
    r.continuous = false;
    r.onresult = (e) => {
      const parts: string[] = [];
      for (let i = 0; i < e.results.length; i++) parts.push(e.results[i][0]?.transcript ?? "");
      const text = parts.join(" ").trim();
      if (text) cb.current(text);
    };
    r.onend = () => setListening(false);
    r.onerror = () => setListening(false);
    rec.current = r;
    setListening(true);
    r.start();
  }, []);
  useEffect(() => () => rec.current?.stop(), []);
  return { supported, listening, start, stop };
}
