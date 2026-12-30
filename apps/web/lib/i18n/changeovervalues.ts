"use client";
import { useLocale } from "./current-locale";
import type { Locale, Translate } from "./locale";
import { changeoverValuesTranslator } from "./changeovervalues-catalog";

/** `useT` for the words in messages/changeovervalues. */
export function useChangeoverValuesT(): { t: Translate; locale: Locale } {
  const { locale } = useLocale();
  return { t: changeoverValuesTranslator(locale), locale };
}
