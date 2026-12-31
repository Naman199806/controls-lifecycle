/** The words of how a file's numbers and dates were read, kept out of every other page's first load (see ./connect-catalog). */
import en from "../../messages/reading/en.json" with { type: "json" };
import { es } from "./es-words";
import { translateFrom, type Catalogs, type Locale, type Translate } from "./locale";

export const readingCatalogs: Catalogs = { en, es };
export const readingTranslator = (locale: Locale): Translate => (key, vars) => translateFrom(readingCatalogs, locale, key, vars);
