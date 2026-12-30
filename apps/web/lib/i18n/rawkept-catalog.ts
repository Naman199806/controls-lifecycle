/** The words of the "raw values were removed" note (brief 376), kept out of every other page's first load. */
import en from "../../messages/rawkept/en.json" with { type: "json" };
import { es } from "./es-words";
import { translateFrom, type Catalogs, type Locale, type Translate } from "./locale";

export const rawKeptCatalogs: Catalogs = { en, es };
export const rawKeptTranslator = (locale: Locale): Translate => (key, vars) => translateFrom(rawKeptCatalogs, locale, key, vars);
