"use client";
/** The current language in the browser (brief 131): the person's choice kept on this device (so the floor app
 *  works offline), else the browser language, else English. The server renders English; the browser switches once
 *  it has mounted. A saved account-level choice (user_locale, tenant default) is read by the API in a later wiring
 *  step: see the PR's integration notes. */
import { useCallback, useSyncExternalStore } from "react";
import { DEFAULT_LOCALE, resolveLocale, translator, type Locale, type Translate } from "./index";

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

export function useT(): { t: Translate; locale: Locale } {
  const { locale } = useLocale();
  return { t: translator(locale), locale };
}
