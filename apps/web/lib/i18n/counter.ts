"use client";
import { counterTranslator } from "./counter-catalog";
import { useLocale } from "./current-locale";
import type { Locale, Translate } from "./locale";

/** `useT` for the words in messages/counter. */
export function useCounterT(): { t: Translate; locale: Locale } {
  const { locale } = useLocale();
  return { t: counterTranslator(locale), locale };
}
