/** Tiny message catalog (brief 131): flat JSON per language, `{name}` placeholders, `_one` / `_other` plurals.
 *  No library. Part numbers, tag names and PLC addresses are data, never catalog text, so they are never translated.
 *  The English catalog is the fallback: a missing Spanish key shows English, never a raw key.
 *  The catalog-completeness test (index.test.ts) keeps the two files in step. */
import en from "./en.json" with { type: "json" };
import es from "./es.json" with { type: "json" };
import enFloor from "../../messages/en.json" with { type: "json" };
import esFloor from "../../messages/es.json" with { type: "json" };
import { translateFrom, type Catalogs, type Locale, type Translate, type Vars } from "./locale";
import { shellCatalogs } from "./shell-catalog";

export * from "./locale";

/** `lib/i18n/*.json` holds brief 131's screens; `messages/*.json` the floor pages added by brief 304;
 *  `messages/shell/*.json` the app shell (brief 319). */
const CATALOGS: Catalogs = { en: { ...en, ...enFloor, ...shellCatalogs.en }, es: { ...es, ...esFloor, ...shellCatalogs.es } };

export const translate = (locale: Locale, key: string, vars?: Vars): string => translateFrom(CATALOGS, locale, key, vars);

export function translator(locale: Locale): Translate {
  return (key, vars) => translate(locale, key, vars);
}

export const catalogs = CATALOGS;
