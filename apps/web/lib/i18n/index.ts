/** Tiny message catalog (brief 131): flat JSON per language, `{name}` placeholders, `_one` / `_other` plurals.
 *  No library. Part numbers, tag names and PLC addresses are data, never catalog text, so they are never translated.
 *  The English catalog is the fallback: a missing Spanish key shows English, never a raw key.
 *  The catalog-completeness test (index.test.ts) keeps the two files in step. */
import en from "./en.json" with { type: "json" };
import es from "./es.json" with { type: "json" };

export const LOCALES = ["en", "es"] as const;
export type Locale = (typeof LOCALES)[number];
export const DEFAULT_LOCALE: Locale = "en";

export type Vars = Record<string, string | number>;
export type Translate = (key: string, vars?: Vars) => string;

const CATALOGS: Record<Locale, Record<string, string>> = { en, es };

/** 'es', 'es-MX', 'ES_us' -> 'es'; anything unsupported -> the default. */
export function normalizeLocale(value: string | null | undefined): Locale {
  return supported(value) ?? DEFAULT_LOCALE;
}

function supported(value: string | null | undefined): Locale | null {
  const base = (value ?? "").replace("_", "-").split("-")[0].trim().toLowerCase();
  return (LOCALES as readonly string[]).includes(base) ? (base as Locale) : null;
}

/** The person's stored choice, then the tenant default, then the browser language, then English. */
export function resolveLocale(o: { stored?: string | null; tenantDefault?: string | null; browser?: string | null }): Locale {
  return supported(o.stored) ?? supported(o.tenantDefault) ?? supported(o.browser) ?? DEFAULT_LOCALE;
}

export function translate(locale: Locale, key: string, vars?: Vars): string {
  const cat = CATALOGS[locale];
  let k = key;
  if (vars && typeof vars.n === "number") {
    const plural = `${key}_${vars.n === 1 ? "one" : "other"}`;
    if (plural in cat || plural in CATALOGS.en) k = plural;
  }
  const raw = cat[k] ?? CATALOGS.en[k] ?? key;
  return vars ? raw.replace(/\{(\w+)\}/g, (m, name: string) => (name in vars ? String(vars[name]) : m)) : raw;
}

export function translator(locale: Locale): Translate {
  return (key, vars) => translate(locale, key, vars);
}

export const catalogs = CATALOGS;
