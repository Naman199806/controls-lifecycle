/** The words of "Before the visit" (brief 378), kept out of every other page's first load (see ./connect-catalog). */
import en from "../../messages/beforevisit/en.json" with { type: "json" };
import { es } from "./es-words";
import { translateFrom, type Catalogs, type Locale, type Translate } from "./locale";

export const beforeVisitCatalogs: Catalogs = { en, es };
export const beforeVisitTranslator = (locale: Locale): Translate => (key, vars) => translateFrom(beforeVisitCatalogs, locale, key, vars);
