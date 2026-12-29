"use client";
import { useLocale } from "./current-locale";
import { identityTranslator } from "./identity-catalog";
import type { Locale, Translate } from "./locale";

/** `useT` for the words in messages/identity. */
export function useIdentityT(): { t: Translate; locale: Locale } {
  const { locale } = useLocale();
  return { t: identityTranslator(locale), locale };
}
