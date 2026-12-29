"use client";
import { useLocale } from "./current-locale";
import type { Translate } from "./locale";
import { settingsNavTranslator } from "./settingsnav-catalog";

/** `useT` for the words in messages/settingsnav. */
export function useSettingsNavT(): { t: Translate } {
  const { locale } = useLocale();
  return { t: settingsNavTranslator(locale) };
}
