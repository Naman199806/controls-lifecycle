/** The words of the settings menu, kept out of every other page's first load (see ./connect-catalog). */
import en from "../../messages/settingsnav/en.json" with { type: "json" };
import { es } from "./es-words";
import { translateFrom, type Catalogs, type Locale, type Translate } from "./locale";

export const settingsNavCatalogs: Catalogs = { en, es };
export const settingsNavTranslator = (locale: Locale): Translate => (key, vars) => translateFrom(settingsNavCatalogs, locale, key, vars);
