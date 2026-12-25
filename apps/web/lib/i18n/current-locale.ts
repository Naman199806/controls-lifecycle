"use client";
/** The current language in the browser (brief 131): the choice kept on this device (so the floor app works offline),
 *  else the browser language, else English. The server renders English; the browser switches once it has mounted.
 *  Signed in, this copy is a cache of the person's account (brief 319: features/floor-mode/account). No catalog here.
 *  Brief 348: Spanish is fetched only when chosen; until it is here the app shows English. */
import { useCallback, useSyncExternalStore } from "react";
import { emitChoice } from "../settings-choice";
import { loadSpanish, spanishReady } from "./es-words";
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

/** The language on screen: the chosen one, or English while its words are still on the way. */
export function shownLocale(): Locale {
  const chosen = currentLocale();
  return chosen === "es" && !spanishReady() ? DEFAULT_LOCALE : chosen;
}

/** Fetches the words the chosen language needs, then draws again. With no signal and none saved, English stays. */
function want(): void {
  if (currentLocale() === "es" && !spanishReady()) void loadSpanish().then(refreshLocale, () => undefined);
}
if (typeof window !== "undefined") want();

export function setLocale(locale: Locale): void {
  try { window.localStorage.setItem(KEY, locale); } catch { /* private mode: the choice lasts until reload */ }
  refreshLocale();
  emitChoice({ locale });
}

/** The saved language changed under us (the account's arrived, brief 319): draw again. */
export function refreshLocale(): void {
  want();
  listeners.forEach((l) => l());
}

function subscribe(cb: () => void) {
  listeners.add(cb);
  want();
  const changed = () => { want(); cb(); };
  window.addEventListener("storage", changed);
  window.addEventListener("online", want);
  return () => { listeners.delete(cb); window.removeEventListener("storage", changed); window.removeEventListener("online", want); };
}

/** `locale` is what to draw with; `chosen` is what the person picked (for the picker itself). */
export function useLocale(): { locale: Locale; chosen: Locale; set: (l: Locale) => void } {
  const locale = useSyncExternalStore(subscribe, shownLocale, () => DEFAULT_LOCALE);
  const chosen = useSyncExternalStore(subscribe, currentLocale, () => DEFAULT_LOCALE);
  return { locale, chosen, set: useCallback((l: Locale) => setLocale(l), []) };
}
