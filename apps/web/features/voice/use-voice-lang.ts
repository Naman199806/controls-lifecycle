"use client";
/** The voice language: the one picked last on this device, else the browser's, else English. */
import { useCallback, useState, useSyncExternalStore } from "react";
import { VOICE_LANGS } from "./i18n";
import { pickLanguage } from "./logic";
import { canRecognize, canSpeak } from "./speech";
import type { VoiceLang } from "./types";

const KEY = "racklore.voice.lang";
const noop = () => () => {};

function stored(): VoiceLang {
  let saved: string | null = null;
  try { saved = window.localStorage.getItem(KEY); } catch { /* private mode */ }
  const hit = VOICE_LANGS.find((l) => l.code === saved);
  return hit ? hit.code : pickLanguage(navigator.languages);
}

export function useVoiceLang(): [VoiceLang, (l: VoiceLang) => void] {
  const initial = useSyncExternalStore(noop, stored, () => "en" as VoiceLang);
  const [chosen, setChosen] = useState<VoiceLang | null>(null);
  const choose = useCallback((l: VoiceLang) => {
    setChosen(l);
    try { window.localStorage.setItem(KEY, l); } catch { /* private mode */ }
  }, []);
  return [chosen ?? initial, choose];
}

export function useSpeechSupport(): { recognize: boolean; speak: boolean } {
  const recognize = useSyncExternalStore(noop, canRecognize, () => false);
  const speak = useSyncExternalStore(noop, canSpeak, () => false);
  return { recognize, speak };
}
