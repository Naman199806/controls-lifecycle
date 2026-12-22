/** Which language (brief 131), without any message catalog, so the app shell can ask without loading every screen's
 *  words into every page (brief 319). */
export const LOCALES = ["en", "es"] as const;
export type Locale = (typeof LOCALES)[number];
export const DEFAULT_LOCALE: Locale = "en";

export type Vars = Record<string, string | number>;
export type Translate = (key: string, vars?: Vars) => string;
export type Catalogs = Record<Locale, Record<string, string>>;

/** The tag numbers and dates are formatted with: US plants, so es is es-US (decimal point, 12 h clock). */
export const intlTag = (locale: Locale): string => (locale === "es" ? "es-US" : "en-US");
export const formatNumber = (locale: Locale, n: number, o?: Intl.NumberFormatOptions): string => n.toLocaleString(intlTag(locale), o);
export const formatDate = (locale: Locale, iso: string | number | Date, o?: Intl.DateTimeFormatOptions): string => new Date(iso).toLocaleString(intlTag(locale), o);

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

export function translateFrom(catalogs: Catalogs, locale: Locale, key: string, vars?: Vars): string {
  const cat = catalogs[locale];
  let k = key;
  if (vars && typeof vars.n === "number") {
    const plural = `${key}_${vars.n === 1 ? "one" : "other"}`;
    if (plural in cat || plural in catalogs.en) k = plural;
  }
  const raw = cat[k] ?? catalogs.en[k] ?? key;
  return vars ? raw.replace(/\{(\w+)\}/g, (m, name: string) => (name in vars ? String(vars[name]) : m)) : raw;
}
