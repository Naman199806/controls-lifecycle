"use client";
import { apiKeysTranslator } from "./apikeys-catalog";
import { useLocale } from "./current-locale";
import type { Locale, Translate } from "./locale";

/** `useT` for the words in messages/apikeys. */
export function useApiKeysT(): { t: Translate; locale: Locale } {
  const { locale } = useLocale();
  return { t: apiKeysTranslator(locale), locale };
}
