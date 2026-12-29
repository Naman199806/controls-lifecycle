"use client";
import { useLocale } from "./current-locale";
import { machineTestTranslator } from "./machinetest-catalog";
import type { Locale, Translate } from "./locale";

/** `useT` for the words in messages/machinetest. */
export function useMachineTestT(): { t: Translate; locale: Locale } {
  const { locale } = useLocale();
  return { t: machineTestTranslator(locale), locale };
}
