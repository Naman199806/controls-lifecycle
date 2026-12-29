/** The words of the API keys page (brief 371), kept out of every other page's first load (see ./connect-catalog). */
import en from "../../messages/apikeys/en.json" with { type: "json" };
import { es } from "./es-words";
import { translateFrom, type Catalogs, type Locale, type Translate } from "./locale";

export const apiKeysCatalogs: Catalogs = { en, es };
export const apiKeysTranslator = (locale: Locale): Translate => (key, vars) => translateFrom(apiKeysCatalogs, locale, key, vars);
