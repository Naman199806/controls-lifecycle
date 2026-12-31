"use client";
import { useLocale } from "./current-locale";
import { partsReadTranslator } from "./partsread-catalog";
import type { Locale, Translate } from "./locale";

/** `useT` for the words in messages/partsread. */
export function usePartsReadT(): { t: Translate; locale: Locale } {
  const { locale } = useLocale();
  return { t: partsReadTranslator(locale), locale };
}
