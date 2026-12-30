/** The words of "what the source says it is" (brief 377), kept out of every other page's first load (see ./connect-catalog). */
import en from "../../messages/identity/en.json" with { type: "json" };
import { es } from "./es-words";
import { translateFrom, type Catalogs, type Locale, type Translate } from "./locale";

export const identityCatalogs: Catalogs = { en, es };
export const identityTranslator = (locale: Locale): Translate => (key, vars) => translateFrom(identityCatalogs, locale, key, vars);
