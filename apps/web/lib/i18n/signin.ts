"use client";
import { useLocale } from "./current-locale";
import { signinTranslator } from "./signin-catalog";
import type { Locale, Translate } from "./locale";

/** `useT` for the words in messages/signin. */
export function useSigninT(): { t: Translate; locale: Locale } {
  const { locale } = useLocale();
  return { t: signinTranslator(locale), locale };
}
