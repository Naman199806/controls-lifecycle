/** The words of the counters panel on a live connection (brief 382), kept out of every other page's first load. */
import en from "../../messages/counter/en.json" with { type: "json" };
import { es } from "./es-words";
import { translateFrom, type Catalogs, type Locale, type Translate } from "./locale";

export const counterCatalogs: Catalogs = { en, es };
export const counterTranslator = (locale: Locale): Translate => (key, vars) => translateFrom(counterCatalogs, locale, key, vars);
