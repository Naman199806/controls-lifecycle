/** The words of "which source" under a number (brief 373), kept out of every page's first load (see ./connect-catalog). */
import en from "../../messages/source/en.json" with { type: "json" };
import { es } from "./es-words";
import { translateFrom, type Catalogs, type Locale, type Translate } from "./locale";

export const sourceCatalogs: Catalogs = { en, es };
export const sourceTranslator = (locale: Locale): Translate => (key, vars) => translateFrom(sourceCatalogs, locale, key, vars);
