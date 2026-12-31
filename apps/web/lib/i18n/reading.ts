"use client";
import { useLocale } from "./current-locale";
import { readingTranslator } from "./reading-catalog";
import type { Locale, Translate } from "./locale";

/** `useT` for the words in messages/reading. */
export function useReadingT(): { t: Translate; locale: Locale } {
  const { locale } = useLocale();
  return { t: readingTranslator(locale), locale };
}
