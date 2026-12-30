"use client";
import { useLocale } from "./current-locale";
import { beforeVisitTranslator } from "./beforevisit-catalog";
import type { Locale, Translate } from "./locale";

/** `useT` for the words in messages/beforevisit. */
export function useBeforeVisitT(): { t: Translate; locale: Locale } {
  const { locale } = useLocale();
  return { t: beforeVisitTranslator(locale), locale };
}
