/** The words of "Live against theirs" on the KPI check page, kept out of every other page's first load (see ./connect-catalog). */
import en from "../../messages/kpilive/en.json" with { type: "json" };
import { es } from "./es-words";
import { translateFrom, type Catalogs, type Locale, type Translate } from "./locale";

export const kpiLiveCatalogs: Catalogs = { en, es };
export const kpiLiveTranslator = (locale: Locale): Translate => (key, vars) => translateFrom(kpiLiveCatalogs, locale, key, vars);
