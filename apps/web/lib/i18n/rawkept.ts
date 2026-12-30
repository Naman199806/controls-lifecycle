"use client";
import { useLocale } from "./current-locale";
import type { Locale, Translate } from "./locale";
import { rawKeptTranslator } from "./rawkept-catalog";

/** `useT` for the words in messages/rawkept. */
export function useRawKeptT(): { t: Translate; locale: Locale } {
  const { locale } = useLocale();
  return { t: rawKeptTranslator(locale), locale };
}
