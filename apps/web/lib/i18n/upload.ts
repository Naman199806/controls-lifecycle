"use client";
import { useLocale } from "./current-locale";
import { uploadTranslator } from "./upload-catalog";
import type { Locale, Translate } from "./locale";

/** `useT` for the words in messages/upload. */
export function useUploadT(): { t: Translate; locale: Locale } {
  const { locale } = useLocale();
  return { t: uploadTranslator(locale), locale };
}
