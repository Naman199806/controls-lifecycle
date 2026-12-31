"use client";
import { useLocale } from "./current-locale";
import { setupTranslator } from "./setup-catalog";
import type { Locale, Translate } from "./locale";

/** `useT` for the words in messages/setup. */
export function useSetupT(): { t: Translate; locale: Locale } {
  const { locale } = useLocale();
  return { t: setupTranslator(locale), locale };
}
