"use client";
/** The current language in the browser (brief 131): the choice kept on this device (so the floor app works offline),
 *  else the browser language, else English. The server renders English; the browser switches once it has mounted.
 *  Signed in, this copy is a cache of the person's account (brief 319: features/floor-mode/account). No catalog here. */
import { useCallback, useSyncExternalStore } from "react";
import { emitChoice } from "../settings-choice";
import { DEFAULT_LOCALE, resolveLocale, type Locale } from "./locale";

const KEY = "rl.locale";
const listeners = new Set<() => void>();

/** The language right now, for code outside React (the offline queue's messages). */
export function currentLocale(): Locale {
  try {
    return resolveLocale({ stored: window.localStorage.getItem(KEY), browser: window.navigator.language });
  } catch {
    return DEFAULT_LOCALE;
  }
}

export function setLocale(locale: Locale): void {
  try { window.localStorage.setItem(KEY, locale); } catch { /* private mode: the choice lasts until reload */ }
  refreshLocale();
  emitChoice({ locale });
}

/** The saved language changed under us (the account's arrived, brief 319): draw again. */
export function refreshLocale(): void {
  listeners.forEach((l) => l());
}

function subscribe(cb: () => void) {
  listeners.add(cb);
  window.addEventListener("storage", cb);
  return () => { listeners.delete(cb); window.removeEventListener("storage", cb); };
}

export function useLocale(): { locale: Locale; set: (l: Locale) => void } {
  const locale = useSyncExternalStore(subscribe, currentLocale, () => DEFAULT_LOCALE);
  return { locale, set: useCallback((l: Locale) => setLocale(l), []) };
}
