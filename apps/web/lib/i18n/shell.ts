"use client";
import { useLocale } from "./current-locale";
import type { Translate } from "./locale";
import { shellTranslator } from "./shell-catalog";

export function useShellT(): { t: Translate } {
  const { locale } = useLocale();
  return { t: shellTranslator(locale) };
}
