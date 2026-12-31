/** The words about parts made while not read, only on the pages that show parts (see ./connect-catalog). */
import en from "../../messages/partsread/en.json" with { type: "json" };
import { es } from "./es-words";
import { translateFrom, type Catalogs, type Locale, type Translate } from "./locale";

export const partsReadCatalogs: Catalogs = { en, es };
export const partsReadTranslator = (locale: Locale): Translate => (key, vars) => translateFrom(partsReadCatalogs, locale, key, vars);
