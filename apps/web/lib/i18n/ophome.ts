"use client";
import { useLocale } from "./current-locale";
import { opHomeTranslator } from "./ophome-catalog";
import type { Locale, Translate } from "./locale";

/** `useT` for the words in messages/ophome. */
export function useOpHomeT(): { t: Translate; locale: Locale } {
  const { locale } = useLocale();
  return { t: opHomeTranslator(locale), locale };
}
