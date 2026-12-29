"use client";
import { useLocale } from "./current-locale";
import { sourceTranslator } from "./source-catalog";
import type { Locale, Translate } from "./locale";

/** `useT` for the words in messages/source. */
export function useSourceT(): { t: Translate; locale: Locale } {
  const { locale } = useLocale();
  return { t: sourceTranslator(locale), locale };
}
