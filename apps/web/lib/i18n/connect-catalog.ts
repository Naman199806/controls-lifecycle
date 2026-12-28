/** The words for connecting a plant and keeping it read (signals, a source's clock, the plant PC), kept apart from the
 *  screens' catalogs: they are used by a few lazily loaded parts and must not travel with every page's first load.
 *  Spanish is one file for everything (./es-words). */
import en from "../../messages/connect/en.json" with { type: "json" };
import { es } from "./es-words";
import { translateFrom, type Catalogs, type Locale, type Translate } from "./locale";

export const connectCatalogs: Catalogs = { en, es };
export const connectTranslator = (locale: Locale): Translate => (key, vars) => translateFrom(connectCatalogs, locale, key, vars);
