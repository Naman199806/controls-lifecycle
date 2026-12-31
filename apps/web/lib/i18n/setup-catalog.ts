/** The words of the first setup (brief 385), kept out of every other page's first load (see ./connect-catalog). */
import en from "../../messages/setup/en.json" with { type: "json" };
import { es } from "./es-words";
import { translateFrom, type Catalogs, type Locale, type Translate } from "./locale";

export const setupCatalogs: Catalogs = { en, es };
export const setupTranslator = (locale: Locale): Translate => (key, vars) => translateFrom(setupCatalogs, locale, key, vars);
