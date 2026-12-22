"use client";
/** The language plus every screen's words, for pages. The app shell uses ./shell, which carries only its own. */
import { useLocale } from "./current-locale";
import { translator, type Locale, type Translate } from "./index";

export { currentLocale, refreshLocale, setLocale, useLocale } from "./current-locale";

export function useT(): { t: Translate; locale: Locale } {
  const { locale } = useLocale();
  return { t: translator(locale), locale };
}
