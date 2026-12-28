"use client";
import { useLocale } from "./current-locale";
import { kpiLiveTranslator } from "./kpilive-catalog";
import type { Locale, Translate } from "./locale";

/** `useT` for the words in messages/kpilive. */
export function useKpiLiveT(): { t: Translate; locale: Locale } {
  const { locale } = useLocale();
  return { t: kpiLiveTranslator(locale), locale };
}
