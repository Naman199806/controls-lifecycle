"use client";
import { connectTranslator } from "./connect-catalog";
import { useLocale } from "./current-locale";
import type { Locale, Translate } from "./locale";

/** `useT` for the words in messages/connect. */
export function useConnectT(): { t: Translate; locale: Locale } {
  const { locale } = useLocale();
  return { t: connectTranslator(locale), locale };
}
