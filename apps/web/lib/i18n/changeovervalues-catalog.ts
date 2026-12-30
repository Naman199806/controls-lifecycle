/** The words for the values a stored changeover came from (brief 380), kept out of every other page's first load. */
import en from "../../messages/changeovervalues/en.json" with { type: "json" };
import { es } from "./es-words";
import { translateFrom, type Catalogs, type Locale, type Translate } from "./locale";

export const changeoverValuesCatalogs: Catalogs = { en, es };
export const changeoverValuesTranslator = (locale: Locale): Translate => (key, vars) => translateFrom(changeoverValuesCatalogs, locale, key, vars);
