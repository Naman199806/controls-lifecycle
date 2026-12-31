/** The words of an operator's Home, kept out of every other page's first load (see ./connect-catalog). */
import en from "../../messages/ophome/en.json" with { type: "json" };
import { es } from "./es-words";
import { translateFrom, type Catalogs, type Locale, type Translate } from "./locale";

export const opHomeCatalogs: Catalogs = { en, es };
export const opHomeTranslator = (locale: Locale): Translate => (key, vars) => translateFrom(opHomeCatalogs, locale, key, vars);
